// AppKit and AVFoundation controls that Blood's ui package does not provide:
// - the message composer, one NSTextView per conversation, so its text, selection, undo history
//   and half-typed accents cannot reach another conversation
// - a file or picture the person pastes or drops on it, kept for clips.m on a private pasteboard
// - voice note playback
// - writing a snapshot with the composer drawn over the scene
// - clock facts from the user's locale
// Everything here runs on the main thread except wblood_ui_wake.
#if !__has_feature(objc_arc)
#error "native.m requires -fobjc-arc"
#endif
#import <AVFoundation/AVFoundation.h>
#import <Cocoa/Cocoa.h>
#import <LocalAuthentication/LocalAuthentication.h>
#import <ImageIO/ImageIO.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#include <stdint.h>
#include <errno.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <string.h>
#include <time.h>

extern void *blood_mac_nswindow(uint64_t host);
extern uint64_t blood_ui_post_event(uint64_t host, uint64_t kind, uint64_t mods, int64_t a, int64_t b);

// Outside pkg/ui's own event kinds, so routing ignores it and the poll simply returns.
#define WBLOOD_WAKE_KIND 0x4002u
#define CHORD_CAP 64
#define QUEUE_CAP 64

enum { MOD_CMD = 1, MOD_SHIFT = 2, MOD_OPT = 4, MOD_CTRL = 8 };
enum { CMD_SEND = 1, CMD_ESCAPE = 2, CMD_TEXT = 3, CMD_FOCUS = 4, CMD_AUTH_YES = 5, CMD_AUTH_NO = 6, CMD_OFFER = 7, CMD_RETURN = 8, CMD_CHORD = 100 };
// message_views.blood and device_window.blood name these: an edited message or caption, and the reply
// to a chat of a linked account. Every other number is a sample chat's own.
#define EDITOR UINT64_MAX
#define LIVE_EDITOR (UINT64_MAX - 1)
// paste.blood names these.
enum { OFFER_NOTHING, OFFER_FILE, OFFER_PICTURE, OFFER_MANY, OFFER_TOO_LARGE, OFFER_UNREADABLE };

typedef struct { uint32_t key; uint32_t mods; } Chord;

static uint64_t g_host;
static NSWindow *g_window;
static BOOL g_offscreen;
static NSView *g_holder;
static NSMutableDictionary<NSNumber *, NSScrollView *> *g_composers;
static uint64_t g_shown;
static Chord g_chords[CHORD_CAP];
static uint64_t g_chord_count;
static uint64_t g_queue[QUEUE_CAP];
static uint64_t g_queue_len;
static AVAudioPlayer *g_player;
static float g_volume = 1.0f;

static CGFloat g_size = 14.0, g_line = 20.0;
static NSColor *g_ink, *g_faint, *g_accent;
static BOOL g_dark;
static BOOL g_spell = YES;

static NSString *text_of(const uint8_t *bytes, size_t len) {
    NSString *s = len ? [[NSString alloc] initWithBytes:bytes length:len encoding:NSUTF8StringEncoding] : @"";
    return s ?: @"";
}

static NSColor *color_of(uint32_t rgb) {
    return [NSColor colorWithSRGBRed:((rgb >> 16) & 255) / 255.0 green:((rgb >> 8) & 255) / 255.0
                                blue:(rgb & 255) / 255.0 alpha:1.0];
}

void wblood_ui_wake(uint64_t host) { (void)blood_ui_post_event(host, WBLOOD_WAKE_KIND, 0, 0, 0); }

static BOOL enqueue(uint64_t command) {
    BOOL each = command >= CMD_CHORD || command == CMD_SEND || command == CMD_RETURN;
    if (g_queue_len > 0 && g_queue[g_queue_len - 1] == command && !each) return YES;
    BOOL room = g_queue_len < QUEUE_CAP;
    if (room) g_queue[g_queue_len++] = command;
    if (!g_offscreen) wblood_ui_wake(g_host);
    return room;
}

uint64_t wblood_ui_take_command(void) {
    if (g_queue_len == 0) return 0;
    uint64_t first = g_queue[0];
    memmove(g_queue, g_queue + 1, (--g_queue_len) * sizeof(uint64_t));
    return first;
}

static uint32_t mods_of(NSEventModifierFlags f) {
    return ((f & NSEventModifierFlagCommand) ? MOD_CMD : 0) | ((f & NSEventModifierFlagShift) ? MOD_SHIFT : 0) |
           ((f & NSEventModifierFlagOption) ? MOD_OPT : 0) | ((f & NSEventModifierFlagControl) ? MOD_CTRL : 0);
}

// The scene owns the shortcut table. The text view only needs to know which keys to give up.
static BOOL take_chord(NSEvent *e, BOOL empty) {
    NSString *chars = [e charactersIgnoringModifiers].lowercaseString;
    if (chars.length == 0) return NO;
    uint32_t key = [chars characterAtIndex:0], mods = mods_of(e.modifierFlags);
    // Plain arrows move the caret, until there is no text for it to move in.
    if (mods == 0 && !empty && (key == NSUpArrowFunctionKey || key == NSDownArrowFunctionKey)) return NO;
    for (uint64_t i = 0; i < g_chord_count; i++) {
        if (g_chords[i].key == key && g_chords[i].mods == mods) {
            enqueue(CMD_CHORD + i);
            return YES;
        }
    }
    return NO;
}

void wblood_ui_add_chord(uint32_t key, uint32_t mods) {
    if (g_chord_count < CHORD_CAP) g_chords[g_chord_count++] = (Chord){ key, mods };
}

// MARK: Files offered to a composer

// The last paste or drop that held a file or picture: whose composer, what, and a private copy.
static uint64_t g_offer_chat, g_offer_kind;
static NSPasteboard *g_offer_board;
static const NSUInteger kOfferMaxBytes = 256 << 20; // clips.m keeps nothing larger.

// Only files the source marked as files. Words that look like a path or a file address stay words.
static NSArray<NSURL *> *offered_files(NSPasteboard *pb) {
    if (![pb availableTypeFromArray:@[ NSPasteboardTypeFileURL ]]) return @[];
    return [pb readObjectsForClasses:@[ NSURL.class ] options:@{ NSPasteboardURLReadingFileURLsOnlyKey : @YES }] ?: @[];
}

// The form of a picture to keep, most compact first. Nil without one, and when there are words too:
// copied text with a picture in it is still a paste of words.
static NSPasteboardType offered_picture(NSPasteboard *pb) {
    if ([pb availableTypeFromArray:@[ NSPasteboardTypeString, NSPasteboardTypeRTF, NSPasteboardTypeRTFD, NSPasteboardTypeHTML ]]) return nil;
    return [pb availableTypeFromArray:@[ NSPasteboardTypePNG, UTTypeJPEG.identifier, UTTypeHEIC.identifier, UTTypeGIF.identifier, NSPasteboardTypeTIFF ]];
}

// Look at types on the drag pasteboard only while a drag is in progress.
static BOOL offers_attachment(NSPasteboard *pb) {
    return [pb availableTypeFromArray:@[ NSPasteboardTypeFileURL ]] != nil || offered_picture(pb) != nil;
}

static void forget_offer(void) {
    [g_offer_board releaseGlobally];
    g_offer_board = nil;
    g_offer_chat = g_offer_kind = 0;
}

// Takes a paste or drop on `chat`'s composer that holds files or a picture, while the person's own
// action is under way, and copies the one file or picture to a pasteboard of this window's own. The
// scene decides on its next turn whether it may become an attachment. NO leaves it to the text view.
static BOOL offer_from(uint64_t chat, NSPasteboard *pb) {
    NSArray<NSURL *> *urls = offered_files(pb);
    NSPasteboardType picture = urls.count ? nil : offered_picture(pb);
    if (!urls.count && !picture) return NO;
    forget_offer();
    g_offer_chat = chat;
    if (urls.count > 1 || pb.pasteboardItems.count > 1) g_offer_kind = OFFER_MANY;
    else {
        NSData *data = picture ? [pb dataForType:picture] : nil;
        NSURL *file = urls.firstObject.filePathURL;
        if (picture && data.length > kOfferMaxBytes) g_offer_kind = OFFER_TOO_LARGE;
        else if ((picture && !data.length) || (!picture && !file)) g_offer_kind = OFFER_UNREADABLE;
        else {
            NSPasteboard *own = [NSPasteboard pasteboardWithUniqueName];
            [own clearContents];
            BOOL kept = picture ? [own setData:data forType:picture] : [own writeObjects:@[ file ]];
            if (kept) {
                g_offer_board = own;
                g_offer_kind = picture ? OFFER_PICTURE : OFFER_FILE;
            } else {
                [own releaseGlobally];
                g_offer_kind = OFFER_UNREADABLE;
            }
        }
    }
    // A full command queue must not strand a private pasteboard.
    if (g_queue_len == QUEUE_CAP && g_queue[g_queue_len-1] != CMD_OFFER) forget_offer();
    else enqueue(CMD_OFFER);
    return YES;
}

// The last offer: what it is, with [chat, name length] in `info` and the private pasteboard's name in
// `name`. OFFER_NOTHING when there is none. The pasteboard stays until wblood_ui_offer_release.
uint64_t wblood_ui_offer_take(uint64_t *info, size_t info_cap, uint8_t *name, size_t cap) {
    @autoreleasepool {
        if (info_cap < 2 || !g_offer_chat) return OFFER_NOTHING;
        const char *board = g_offer_board.name.UTF8String ?: "";
        size_t n = strlen(board);
        if (n > cap) n = 0;
        memcpy(name, board, n);
        info[0] = g_offer_chat;
        info[1] = n;
        uint64_t kind = g_offer_kind;
        g_offer_chat = g_offer_kind = 0;
        return kind;
    }
}

void wblood_ui_offer_release(void) { forget_offer(); }

// The clock of the window's own events, so a click and an edit can be put in order.
static uint64_t uptime_ns(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }

static uint64_t bytes_before(NSUInteger at, NSString *s) {
    return at == NSNotFound ? UINT64_MAX : [[s substringToIndex:MIN(at, s.length)] lengthOfBytesUsingEncoding:NSUTF8StringEncoding];
}

@interface WBReturn : NSObject
@property(nonatomic, copy) NSString *text;
@property(nonatomic) uint64_t from, at;
@end
@implementation WBReturn
@end

// One edit: where it starts, the words it left, whether some of them are still being composed and when.
@interface WBStep : NSObject
@property(nonatomic, copy) NSString *text;
@property(nonatomic) NSUInteger from;
@property(nonatomic) BOOL composing;
@property(nonatomic) uint64_t at;
@end
@implementation WBStep
@end

@interface WBEdits : NSObject <NSTextStorageDelegate>
@property(nonatomic) NSUInteger from, count;
// The edits since the window last looked, the words it saw then and when the last of those came in.
@property(nonatomic, strong) NSMutableArray<WBStep *> *steps;
@property(nonatomic, copy) NSString *seen;
@property(nonatomic) BOOL seenComposing;
@property(nonatomic) uint64_t seenAt;
@end
@implementation WBEdits
- (void)sawText:(NSString *)text {
    self.from = NSNotFound;
    if (self.steps.count) {
        self.seenAt = self.steps.lastObject.at;
        self.seenComposing = self.steps.lastObject.composing;
    }
    [self.steps removeAllObjects];
    self.seen = text;
}
- (void)textStorage:(NSTextStorage *)storage didProcessEditing:(NSTextStorageEditActions)mask range:(NSRange)range changeInLength:(NSInteger)delta {
    if (!(mask & NSTextStorageEditedCharacters)) return;
    self.from = MIN(self.from, range.location);
    self.count++;
    WBStep *step = [WBStep new];
    step.text = storage.string;
    step.from = range.location;
    step.composing = storage.layoutManagers.firstObject.firstTextView.hasMarkedText;
    step.at = uptime_ns();
    [self.steps addObject:step];
    // The hint can be wider than the letters that replace it.
    for (NSLayoutManager *lines in storage.layoutManagers) lines.firstTextView.needsDisplay = YES;
}
@end

@interface WBTextView : NSTextView
@property(nonatomic, strong) NSUndoManager *ownUndo;
@property(nonatomic) uint64_t chat;
@property(nonatomic) BOOL droppingFile;
@property(nonatomic, strong) WBEdits *edits;
@property(nonatomic, strong) NSMutableArray<WBReturn *> *returns;
@property(nonatomic, copy) NSString *killed, *hint;
@property(nonatomic) NSUInteger killSpot, killCount;
@end

@implementation WBTextView
- (NSUndoManager *)undoManager { return self.ownUndo; }

- (uint64_t)takeEdits {
    if (!self.edits || self.textStorage.delegate != self.edits) return 0;
    NSUInteger from = self.edits.from;
    self.edits.from = NSNotFound;
    return bytes_before(from, self.string);
}

- (BOOL)performKeyEquivalent:(NSEvent *)e {
    if (self.window.firstResponder == self && !self.hasMarkedText && take_chord(e, self.string.length == 0)) return YES;
    // ⌘V reaches here before the Edit menu, which a plain text view leaves off for a picture alone.
    if (self.window.firstResponder == self && mods_of(e.modifierFlags) == MOD_CMD && [e.charactersIgnoringModifiers.lowercaseString isEqualToString:@"v"] &&
        [self takesFiles] && offer_from(self.chat, NSPasteboard.generalPasteboard)) return YES;
    return [super performKeyEquivalent:e];
}

- (void)keyDown:(NSEvent *)e {
    if (!self.hasMarkedText && take_chord(e, self.string.length == 0)) return;
    [super keyDown:e];
}

- (void)insertNewline:(id)sender {
    NSEvent *e = NSApp.currentEvent;
    BOOL plain = !(e.modifierFlags & (NSEventModifierFlagShift | NSEventModifierFlagOption));
    // The Return that opened the inbox can still be down when a kept draft takes the keyboard.
    if (plain && e.type == NSEventTypeKeyDown && e.isARepeat && !self.hasMarkedText) return;
    if (!plain || self.hasMarkedText) [self insertNewlineIgnoringFieldEditor:sender];
    else if (self.chat != LIVE_EDITOR) enqueue(CMD_SEND);
    else if (enqueue(CMD_RETURN)) {
        WBReturn *found = [WBReturn new];
        found.text = self.string;
        found.from = [self takeEdits];
        found.at = uptime_ns();
        [self.returns addObject:found];
    }
}

- (void)cancelOperation:(id)sender { enqueue(CMD_ESCAPE); }

- (void)setMarkedText:(id)string selectedRange:(NSRange)selected replacementRange:(NSRange)range {
    [super setMarkedText:string selectedRange:selected replacementRange:range];
    // Taking back a half-typed accent still counts as marked text while its own edit is processed.
    self.edits.steps.lastObject.composing = self.hasMarkedText;
}

// An empty live reply shows its hint, laid out like typed words so the first letter lands where the
// hint was. It is only drawn: never part of the text, a selection or a draft.
- (void)drawRect:(NSRect)dirty {
    [super drawRect:dirty];
    if (self.chat != LIVE_EDITOR || self.string.length || !self.hint.length) return;
    NSMutableDictionary *look = [self.typingAttributes mutableCopy];
    look[NSForegroundColorAttributeName] = g_faint;
    // A layout manager does not keep its text alive.
    NS_VALID_UNTIL_END_OF_SCOPE NSTextStorage *words = [[NSTextStorage alloc] initWithString:self.hint attributes:look];
    NSLayoutManager *lines = [[NSLayoutManager alloc] init];
    NSTextContainer *room = [[NSTextContainer alloc] initWithSize:self.textContainer.size];
    room.lineFragmentPadding = 0;
    room.maximumNumberOfLines = 1;
    room.lineBreakMode = NSLineBreakByTruncatingTail;
    [lines addTextContainer:room];
    [words addLayoutManager:lines];
    [lines drawGlyphsForGlyphRange:[lines glyphRangeForTextContainer:room] atPoint:self.textContainerOrigin];
}

- (BOOL)kill:(SEL)extend orNext:(SEL)next {
    if (self.chat != LIVE_EDITOR) return NO;
    if (self.hasMarkedText || !self.isEditable) return YES;
    NSRange was = self.selectedRange;
    BOOL more = self.killed && !was.length && was.location == self.killSpot && self.edits.count == self.killCount;
    if (!was.length || !next) [self tryToPerform:extend with:self];
    if (next && !self.selectedRange.length) [self tryToPerform:next with:self];
    NSRange gone = self.selectedRange;
    if (!gone.length) return YES;
    NSString *words = [self.string substringWithRange:gone];
    [self breakUndoCoalescing];
    [self insertText:@"" replacementRange:gone];
    if (!more) self.killed = words;
    else self.killed = gone.location < was.location ? [words stringByAppendingString:self.killed] : [self.killed stringByAppendingString:words];
    self.killSpot = self.selectedRange.location;
    self.killCount = self.edits.count;
    return YES;
}
- (BOOL)killForward:(SEL)extend { return [self kill:extend orNext:@selector(moveForwardAndModifySelection:)]; }
- (BOOL)killBackward:(SEL)extend { return [self kill:extend orNext:@selector(moveBackwardAndModifySelection:)]; }
- (void)deleteToEndOfLine:(id)sender { if (![self killForward:@selector(moveToEndOfLineAndModifySelection:)]) [super deleteToEndOfLine:sender]; }
- (void)deleteToBeginningOfLine:(id)sender { if (![self killBackward:@selector(moveToBeginningOfLineAndModifySelection:)]) [super deleteToBeginningOfLine:sender]; }
- (void)deleteToEndOfParagraph:(id)sender { if (![self killForward:@selector(moveToEndOfParagraphAndModifySelection:)]) [super deleteToEndOfParagraph:sender]; }
- (void)deleteToBeginningOfParagraph:(id)sender { if (![self killBackward:@selector(moveToBeginningOfParagraphAndModifySelection:)]) [super deleteToBeginningOfParagraph:sender]; }
- (void)deleteWordForward:(id)sender { if (![self killForward:@selector(moveWordForwardAndModifySelection:)]) [super deleteWordForward:sender]; }
- (void)deleteWordBackward:(id)sender { if (![self killBackward:@selector(moveWordBackwardAndModifySelection:)]) [super deleteWordBackward:sender]; }
- (void)deleteToMark:(id)sender { if (![self kill:@selector(selectToMark:) orNext:NULL]) [super deleteToMark:sender]; }
- (void)yank:(id)sender {
    if (self.chat != LIVE_EDITOR) { [super yank:sender]; return; }
    if (!self.killed.length || self.hasMarkedText) return;
    [self breakUndoCoalescing];
    [self insertText:self.killed replacementRange:self.selectedRange];
}

// Only a conversation's own composer in a window someone uses takes files, and never in the middle of
// a half-typed accent.
- (BOOL)takesFiles {
    return !g_offscreen && self.chat && self.chat == g_shown && self.chat < LIVE_EDITOR && self.isEditable && !self.hasMarkedText;
}

- (BOOL)validateUserInterfaceItem:(id<NSValidatedUserInterfaceItem>)item {
    // Let the explicit Paste action find out what is available. Opening a menu
    // must not inspect the contents or formats on the general pasteboard.
    if (item.action == @selector(paste:) && [self takesFiles]) return YES;
    return [super validateUserInterfaceItem:item];
}

// The person chose Paste. Their clipboard is read here and nowhere else.
- (void)paste:(id)sender {
    if ([self takesFiles] && offer_from(self.chat, NSPasteboard.generalPasteboard)) return;
    [super paste:sender];
}

// Every paste, drop and service ends here. A linked chat only sends words, and a file would put its
// name or path in the message.
- (BOOL)readSelectionFromPasteboard:(NSPasteboard *)pb type:(NSPasteboardType)type {
    if (self.chat == LIVE_EDITOR && offers_attachment(pb)) return NO;
    return [super readSelectionFromPasteboard:pb type:type];
}

- (NSArray<NSPasteboardType> *)acceptableDragTypes {
    if (self.chat == LIVE_EDITOR) return @[ NSPasteboardTypeString ];
    NSMutableArray<NSPasteboardType> *types = [[super acceptableDragTypes] mutableCopy] ?: [NSMutableArray array];
    for (NSPasteboardType t in @[ NSPasteboardTypeFileURL, NSPasteboardTypePNG, NSPasteboardTypeTIFF, UTTypeJPEG.identifier, UTTypeHEIC.identifier, UTTypeGIF.identifier ])
        if (![types containsObject:t]) [types addObject:t];
    return types;
}

- (void)updateDragTypeRegistration {
    [super updateDragTypeRegistration];
    if (self.isEditable) [self registerForDraggedTypes:self.acceptableDragTypes];
}

- (NSDragOperation)draggingEntered:(id<NSDraggingInfo>)info {
    if (self.chat == LIVE_EDITOR && offers_attachment(info.draggingPasteboard)) return NSDragOperationNone;
    self.droppingFile = info.draggingSource != self && [self takesFiles] && offers_attachment(info.draggingPasteboard);
    return self.droppingFile ? info.draggingSourceOperationMask & NSDragOperationCopy : [super draggingEntered:info];
}

- (NSDragOperation)draggingUpdated:(id<NSDraggingInfo>)info {
    if (self.chat == LIVE_EDITOR && offers_attachment(info.draggingPasteboard)) return NSDragOperationNone;
    return self.droppingFile ? info.draggingSourceOperationMask & NSDragOperationCopy : [super draggingUpdated:info];
}

- (void)draggingExited:(id<NSDraggingInfo>)info {
    if (!self.droppingFile) [super draggingExited:info];
    self.droppingFile = NO;
}

- (BOOL)prepareForDragOperation:(id<NSDraggingInfo>)info {
    return self.droppingFile ? [self takesFiles] && (info.draggingSourceOperationMask & NSDragOperationCopy) : [super prepareForDragOperation:info];
}

- (BOOL)performDragOperation:(id<NSDraggingInfo>)info {
    if (self.droppingFile) return [self takesFiles] && (info.draggingSourceOperationMask & NSDragOperationCopy) && offer_from(self.chat, info.draggingPasteboard);
    return [super performDragOperation:info];
}

- (void)concludeDragOperation:(id<NSDraggingInfo>)info {
    if (!self.droppingFile) [super concludeDragOperation:info];
    self.droppingFile = NO;
}

- (void)didChangeText {
    [super didChangeText];
    self.needsDisplay = YES;
    enqueue(CMD_TEXT);
}

- (BOOL)becomeFirstResponder {
    BOOL ok = [super becomeFirstResponder];
    if (ok) enqueue(CMD_FOCUS);
    return ok;
}

- (BOOL)resignFirstResponder {
    BOOL ok = [super resignFirstResponder];
    if (ok) enqueue(CMD_FOCUS);
    return ok;
}

@end

// The family a person chose for messages, or nil for the system font. The scene registers the same
// family with the renderer, so what is typed, measured and drawn is one font.
static NSString *g_message_font;

static CTFontDescriptorRef copy_family(NSString *family) {
    NSDictionary *want = @{ (id)kCTFontFamilyNameAttribute : family,
                            (id)kCTFontTraitsAttribute : @{ (id)kCTFontWeightTrait : @0.0 } };
    CTFontDescriptorRef desc = CTFontDescriptorCreateWithAttributes((__bridge CFDictionaryRef)want);
    NSSet *must = [NSSet setWithObject:(id)kCTFontFamilyNameAttribute];
    CTFontDescriptorRef found = CTFontDescriptorCreateMatchingFontDescriptor(desc, (__bridge CFSetRef)must);
    CFRelease(desc);
    return found;
}

uint64_t wblood_ui_font_known(const uint8_t *name, size_t len) {
    @autoreleasepool {
        NSString *family = text_of(name, len);
        CTFontDescriptorRef found = family.length ? copy_family(family) : NULL;
        if (!found) return 0;
        CFRelease(found);
        return 1;
    }
}

void wblood_ui_message_font(const uint8_t *name, size_t len) {
    @autoreleasepool { g_message_font = len ? text_of(name, len) : nil; }
}

static CTFontRef copy_message_font(CGFloat size) {
    CTFontDescriptorRef found = g_message_font ? copy_family(g_message_font) : NULL;
    if (!found) return CTFontCreateUIFontForLanguage(kCTFontUIFontSystem, size, NULL);
    CTFontRef font = CTFontCreateWithFontDescriptor(found, size, NULL);
    CFRelease(found);
    return font;
}

static void restyle(WBTextView *tv) {
    NSMutableParagraphStyle *p = [[NSMutableParagraphStyle alloc] init];
    p.minimumLineHeight = p.maximumLineHeight = g_line;
    NSFont *font = g_message_font ? (__bridge_transfer NSFont *)copy_message_font(g_size) : [NSFont systemFontOfSize:g_size];
    // A fixed line height hangs all its extra space above the glyphs. Lift the baseline to centre them.
    CGFloat lift = (g_line - (font.ascender - font.descender)) / 2.0;
    tv.typingAttributes = @{ NSFontAttributeName : font, NSForegroundColorAttributeName : g_ink,
                             NSParagraphStyleAttributeName : p, NSBaselineOffsetAttributeName : @(lift) };
    tv.insertionPointColor = g_accent;
    tv.appearance = [NSAppearance appearanceNamed:g_dark ? NSAppearanceNameDarkAqua : NSAppearanceNameAqua];
    if (tv.string.length > 0)
        [tv.textStorage setAttributes:tv.typingAttributes range:NSMakeRange(0, tv.textStorage.length)];
    else if (tv.hint) tv.needsDisplay = YES;
}

static NSScrollView *composer_for(uint64_t chat) {
    NSScrollView *box = g_composers[@(chat)];
    if (box || !g_holder) return box;
    box = [[NSScrollView alloc] initWithFrame:NSMakeRect(0, 0, 400, 20)];
    box.drawsBackground = NO;
    box.hasVerticalScroller = YES;
    box.autohidesScrollers = YES;
    box.scrollerStyle = NSScrollerStyleOverlay;
    box.hidden = YES;
    WBTextView *tv = [[WBTextView alloc] initWithFrame:box.bounds];
    tv.ownUndo = [[NSUndoManager alloc] init];
    tv.chat = chat;
    tv.drawsBackground = NO;
    tv.richText = NO;
    tv.importsGraphics = NO;
    tv.allowsUndo = YES;
    tv.continuousSpellCheckingEnabled = YES;
    tv.automaticTextReplacementEnabled = YES;
    tv.continuousSpellCheckingEnabled = g_spell;
    tv.verticallyResizable = YES;
    tv.horizontallyResizable = NO;
    tv.minSize = NSMakeSize(0, 0);
    tv.maxSize = NSMakeSize(CGFLOAT_MAX, CGFLOAT_MAX);
    tv.autoresizingMask = NSViewWidthSizable;
    tv.textContainerInset = NSZeroSize;
    tv.textContainer.lineFragmentPadding = 0;
    tv.textContainer.widthTracksTextView = YES;
    restyle(tv);
    if (chat == LIVE_EDITOR) {
        (void)tv.layoutManager;
        tv.returns = [NSMutableArray array];
        tv.edits = [WBEdits new];
        tv.edits.steps = [NSMutableArray array];
        [tv.edits sawText:@""];
        tv.textStorage.delegate = tv.edits;
    }
    box.documentView = tv;
    [g_holder addSubview:box];
    [tv updateDragTypeRegistration];
    g_composers[@(chat)] = box;
    return box;
}

static WBTextView *view_for(uint64_t chat) { return (WBTextView *)composer_for(chat).documentView; }
void wblood_ui_focus_scene(void);

// `host` is a live pkg/ui window, or a headless one with `offscreen` set. Offscreen, the composer
// lives in a window that is never ordered in, and the app never activates or shows a Dock icon. That
// window has the scene's size, so a frame means the same place in both.
uint64_t wblood_ui_init(uint64_t host, uint64_t offscreen, double w, double h) {
    @autoreleasepool {
        g_host = host;
        g_offscreen = offscreen != 0;
        g_composers = [NSMutableDictionary dictionary];
        g_ink = NSColor.textColor; g_faint = NSColor.secondaryLabelColor; g_accent = NSColor.controlAccentColor;
        if (g_offscreen) {
            [NSApplication sharedApplication];
            [NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];
            g_window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, w, h)
                                                   styleMask:NSWindowStyleMaskBorderless
                                                     backing:NSBackingStoreBuffered defer:YES];
            g_window.releasedWhenClosed = NO;
        } else {
            g_window = (__bridge NSWindow *)blood_mac_nswindow(host);
            // macOS would keep a picture of the window, and a linked chat with it, to restore later.
            g_window.restorable = NO;
        }
        g_holder = g_window.contentView;
        return g_holder != nil;
    }
}

void wblood_ui_composer_style(double size, double line, uint64_t dark, uint32_t ink, uint32_t faint, uint32_t accent) {
    @autoreleasepool {
        g_size = size; g_line = line; g_dark = dark != 0;
        g_ink = color_of(ink); g_faint = color_of(faint); g_accent = color_of(accent);
        for (NSScrollView *box in g_composers.allValues) restyle((WBTextView *)box.documentView);
    }
}

// Shows `chat`'s composer at a top-left origin rect in the scene's points and hides the others.
// Chat 0 hides them all.
void wblood_ui_composer_place(uint64_t chat, double x, double y, double w, double h, const uint8_t *hint, size_t hint_len) {
    @autoreleasepool {
        NSScrollView *box = chat ? composer_for(chat) : nil;
        if (g_shown != chat && g_shown) {
            NSScrollView *old = g_composers[@(g_shown)];
            BOOL had_focus = g_window.firstResponder == old.documentView;
            old.hidden = YES;
            if (had_focus && box) { box.hidden = NO; [g_window makeFirstResponder:box.documentView]; }
        }
        g_shown = chat;
        if (!box) return;
        NSString *next = text_of(hint, hint_len);
        WBTextView *tv = (WBTextView *)box.documentView;
        tv.accessibilityLabel = next;
        if (chat == LIVE_EDITOR && ![tv.hint isEqualToString:next]) { tv.hint = next; tv.needsDisplay = YES; }
        CGFloat top = g_holder.isFlipped ? y : g_holder.bounds.size.height - y - h;
        NSRect frame = NSMakeRect(x, top, w, h);
        if (!NSEqualRects(box.frame, frame)) box.frame = frame;
        box.hidden = NO;
    }
}

double wblood_ui_composer_height(uint64_t chat, double width) {
    @autoreleasepool {
        WBTextView *tv = view_for(chat);
        if (!tv) return 0;
        if (tv.frame.size.width != width) [tv setFrameSize:NSMakeSize(width, tv.frame.size.height)];
        [tv.layoutManager ensureLayoutForTextContainer:tv.textContainer];
        CGFloat h = [tv.layoutManager usedRectForTextContainer:tv.textContainer].size.height;
        return MAX(h, g_line);
    }
}

// Copies up to `cap` bytes of UTF-8 and returns the full length.
size_t wblood_ui_composer_text(uint64_t chat, uint8_t *out, size_t cap) {
    @autoreleasepool {
        WBTextView *tv = view_for(chat);
        const char *s = tv ? tv.string.UTF8String : "";
        size_t n = s ? strlen(s) : 0;
        if (n && n <= cap) memcpy(out, s, n);
        return n;
    }
}

// Adds text at the insertion point as one undoable edit. Never removes what is there.
uint64_t wblood_ui_composer_insert(uint64_t chat, const uint8_t *bytes, size_t len, uint64_t mode) {
    @autoreleasepool {
        WBTextView *tv = view_for(chat);
        if (!tv || tv.hasMarkedText) return 0;
        NSRange at = NSMakeRange(mode == 2 ? tv.string.length : NSMaxRange(tv.selectedRange), 0);
        NSString *add = text_of(bytes, len);
        if (mode != 1 && at.location > 0) {
            unichar before = [tv.string characterAtIndex:at.location - 1];
            NSCharacterSet *breaks = mode == 2 ? NSCharacterSet.newlineCharacterSet : NSCharacterSet.whitespaceAndNewlineCharacterSet;
            if (![breaks characterIsMember:before]) add = [@"\n" stringByAppendingString:add];
        }
        [tv breakUndoCoalescing];
        if (![tv shouldChangeTextInRange:at replacementString:add]) return 0;
        [tv.textStorage replaceCharactersInRange:at
                            withAttributedString:[[NSAttributedString alloc] initWithString:add attributes:tv.typingAttributes]];
        [tv didChangeText];
        [tv breakUndoCoalescing];
        tv.selectedRange = NSMakeRange(at.location + add.length, 0);
        [tv scrollRangeToVisible:tv.selectedRange];
        return 1;
    }
}

// Replaces everything, without undo. For restoring saved text and clearing after a send.
void wblood_ui_composer_set(uint64_t chat, const uint8_t *bytes, size_t len) {
    @autoreleasepool {
        WBTextView *tv = view_for(chat);
        if (!tv) return;
        [tv unmarkText];
        [tv.textStorage setAttributedString:[[NSAttributedString alloc] initWithString:text_of(bytes, len)
                                                                            attributes:tv.typingAttributes]];
        tv.selectedRange = NSMakeRange(tv.string.length, 0);
        [tv.ownUndo removeAllActions];
        [tv.edits sawText:tv.string];
        [tv.returns removeAllObjects];
        tv.needsDisplay = YES;
    }
}

static WBTextView *existing_view(uint64_t chat) { return (WBTextView *)g_composers[@(chat)].documentView; }

uint64_t wblood_ui_composer_changed(uint64_t chat) {
    @autoreleasepool {
        WBTextView *tv = existing_view(chat);
        if (!tv) return UINT64_MAX;
        uint64_t from = [tv takeEdits];
        [tv.edits sawText:tv.string];
        return from;
    }
}

// How many Returns the window has not handled yet.
uint64_t wblood_ui_composer_waiting(uint64_t chat) {
    @autoreleasepool { return existing_view(chat).returns.count; }
}

// Makes a click on Send the Return it stands for: next in line, with the words of that moment. By the
// time the window hears of a click, the editor has every key of the same poll. The click came at `first`,
// or by `last` when the window can't tell which event it was. Returns 0 and changes nothing when that
// leaves the words in doubt, when a Return was there before it, or while an accent or a Japanese word was
// still being composed. VoiceOver can press Send in the middle of one, with the keyboard still in the reply.
uint64_t wblood_ui_composer_click(uint64_t chat, uint64_t first, uint64_t last) {
    @autoreleasepool {
        WBTextView *tv = existing_view(chat);
        WBEdits *edits = tv.edits;
        WBReturn *next = tv.returns.firstObject;
        if (!edits || tv.textStorage.delegate != edits || first < edits.seenAt || (next && next.at <= last)) return 0;
        NSString *text = edits.seen;
        BOOL composing = edits.seenComposing;
        NSUInteger before = NSNotFound, after = NSNotFound;
        for (WBStep *step in edits.steps) {
            if (step.at > first && step.at <= last) return 0;
            if (step.at <= first) {
                text = step.text;
                composing = step.composing;
                before = MIN(before, step.from);
            } else if (!next || step.at <= next.at) after = MIN(after, step.from);
        }
        if (composing) return 0;
        WBReturn *click = [WBReturn new];
        click.text = text;
        click.from = bytes_before(before, text);
        click.at = first;
        if (next) next.from = bytes_before(after, next.text);
        else edits.from = after;
        [tv.returns insertObject:click atIndex:0];
        return 1;
    }
}

uint64_t wblood_ui_composer_return(uint64_t chat, uint64_t *info, size_t info_cap, uint8_t *out, size_t cap) {
    @autoreleasepool {
        NSMutableArray<WBReturn *> *returns = existing_view(chat).returns;
        if (info_cap < 3 || !returns.count) return 0;
        const char *s = returns[0].text.UTF8String ?: "";
        size_t n = strlen(s);
        info[0] = n;
        info[1] = returns[0].from;
        info[2] = returns[0].at;
        if (n > cap) return 1;
        memcpy(out, s, n);
        [returns removeObjectAtIndex:0];
        return 1;
    }
}

uint64_t wblood_ui_composer_cut(uint64_t chat, uint64_t bytes) {
    @autoreleasepool {
        WBTextView *tv = existing_view(chat);
        if (!tv || tv.hasMarkedText) return 0;
        const char *s = tv.string.UTF8String;
        NSString *sent = s && bytes <= strlen(s) ? [[NSString alloc] initWithBytes:s length:bytes encoding:NSUTF8StringEncoding] : nil;
        NSUInteger n = sent.length;
        if (!n || tv.edits.from < n) return 0;
        NSRange at = tv.selectedRange;
        NSUInteger start = MAX(at.location, n) - n, end = MAX(NSMaxRange(at), n) - n;
        [tv breakUndoCoalescing];
        [tv.textStorage deleteCharactersInRange:NSMakeRange(0, n)];
        [tv.ownUndo removeAllActions];
        tv.selectedRange = NSMakeRange(start, end - start);
        [tv scrollRangeToVisible:tv.selectedRange];
        [tv.edits sawText:tv.string];
        tv.needsDisplay = YES;
        return 1;
    }
}

// The next composer for `chat` is a new view, so nothing typed, undone or ignored by the spelling
// checker in this one can come back.
void wblood_ui_composer_drop(uint64_t chat) {
    @autoreleasepool {
        NSScrollView *box = g_composers[@(chat)];
        if (!box) return;
        WBTextView *tv = (WBTextView *)box.documentView;
        if (g_window.firstResponder == tv) wblood_ui_focus_scene();
        [tv unmarkText];
        [tv.ownUndo removeAllActions];
        [NSSpellChecker.sharedSpellChecker closeSpellDocumentWithTag:tv.spellCheckerDocumentTag];
        tv.string = @"";
        [tv.returns removeAllObjects];
        tv.killed = nil;
        [box removeFromSuperview];
        [g_composers removeObjectForKey:@(chat)];
        if (g_shown == chat) g_shown = 0;
    }
}

void wblood_ui_focus_composer(uint64_t chat) {
    NSScrollView *box = composer_for(chat);
    if (box) [g_window makeFirstResponder:box.documentView];
}

// Gives the keyboard back to the scene: its Metal view is the only NSTextInputClient beside ours.
void wblood_ui_focus_scene(void) {
    if (g_offscreen) { [g_window makeFirstResponder:nil]; return; }
    for (NSView *v in g_holder.subviews)
        if (v.acceptsFirstResponder && [v conformsToProtocol:@protocol(NSTextInputClient)]) {
            [g_window makeFirstResponder:v];
            return;
        }
}

uint64_t wblood_ui_composer_focused(void) {
    return [g_window.firstResponder isKindOfClass:[WBTextView class]] ? 1 : 0;
}

uint64_t wblood_ui_window_active(void) { return g_offscreen || (g_window.isKeyWindow && g_window.isVisible) ? 1 : 0; }

uint64_t wblood_ui_window_seen(void) { return g_offscreen || (g_window.occlusionState & NSWindowOcclusionStateVisible) ? 1 : 0; }

uint64_t wblood_ui_system_dark(void) {
    @autoreleasepool {
        return [[NSUserDefaults.standardUserDefaults stringForKey:@"AppleInterfaceStyle"] isEqualToString:@"Dark"] ? 1 : 0;
    }
}

uint64_t wblood_ui_pt_br(void) { return [NSLocale.preferredLanguages.firstObject hasPrefix:@"pt"] ? 1 : 0; }
uint64_t wblood_ui_reduce_motion(void) { return NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion ? 1 : 0; }

int64_t wblood_ui_utc_offset(int64_t unix_seconds) {
    time_t t = (time_t)unix_seconds;
    struct tm out;
    return localtime_r(&t, &out) ? out.tm_gmtoff : 0;
}

uint64_t wblood_ui_clock_24h(void) {
    @autoreleasepool {
        NSString *f = [NSDateFormatter dateFormatFromTemplate:@"j" options:0 locale:NSLocale.currentLocale];
        return [f containsString:@"a"] ? 0 : 1;
    }
}

int64_t wblood_ui_now(void) { return (int64_t)time(NULL); }

/// Processor time this process has used, on all its threads.
uint64_t wblood_ui_cpu_us(void) { return clock_gettime_nsec_np(CLOCK_PROCESS_CPUTIME_ID) / 1000; }

void wblood_ui_copy(const uint8_t *bytes, size_t len) {
    @autoreleasepool {
        [NSPasteboard.generalPasteboard clearContents];
        [NSPasteboard.generalPasteboard setString:text_of(bytes, len) forType:NSPasteboardTypeString];
    }
}

// Returns the length in milliseconds, or 0 when the file cannot be played.
uint64_t wblood_ui_voice_open(const uint8_t *path, size_t len) {
    @autoreleasepool {
        NSString *p = text_of(path, len);
        g_player = p.length ? [[AVAudioPlayer alloc] initWithContentsOfURL:[NSURL fileURLWithPath:p] error:NULL] : nil;
        g_player.volume = g_volume;
        g_player.enableRate = YES;
        return [g_player prepareToPlay] ? (uint64_t)(g_player.duration * 1000.0) : 0;
    }
}

void wblood_ui_voice_volume(double volume) { g_volume = (float)volume; g_player.volume = g_volume; }
void wblood_ui_voice_speed(uint64_t percent) {
    g_player.rate = percent == 150 ? 1.5f : percent == 200 ? 2.0f : 1.0f;
}
uint64_t wblood_ui_voice_play(void) { return [g_player play] ? 1 : 0; }
void wblood_ui_voice_pause(void) { [g_player pause]; }
void wblood_ui_voice_seek(uint64_t ms) { g_player.currentTime = MIN(ms / 1000.0, g_player.duration); }
uint64_t wblood_ui_voice_playing(void) { return g_player.isPlaying ? 1 : 0; }
uint64_t wblood_ui_voice_position(void) { return g_player ? (uint64_t)(g_player.currentTime * 1000.0) : 0; }

// Where `text` breaks into lines no wider than `width`, in the face the scene draws with. pkg/ui
// draws wrapped text at the font's own line height on the Mac, so the scene places each line itself.
// Writes the widest line in 64ths of a point, then each line's end as a byte offset. Returns how
// many numbers there are, which may be more than `cap`.
uint64_t wblood_ui_break_lines(const uint8_t *bytes, size_t len, double size, double width, uint32_t *out, size_t cap) {
    @autoreleasepool {
        CTFontRef font = copy_message_font(size);
        NSString *text = text_of(bytes, len);
        NSAttributedString *styled = [[NSAttributedString alloc] initWithString:text
                                                                     attributes:@{ (id)kCTFontAttributeName : (__bridge id)font }];
        CFRelease(font);
        CTTypesetterRef setter = CTTypesetterCreateWithAttributedString((__bridge CFAttributedStringRef)styled);
        uint64_t n = 1;
        double widest = 0;
        size_t at_byte = 0;
        for (CFIndex at = 0; setter && at < (CFIndex)text.length;) {
            CFIndex count = MAX(CTTypesetterSuggestLineBreak(setter, at, width), 1);
            CTLineRef line = CTTypesetterCreateLine(setter, CFRangeMake(at, count));
            widest = MAX(widest, CTLineGetTypographicBounds(line, NULL, NULL, NULL) - CTLineGetTrailingWhitespaceWidth(line));
            CFRelease(line);
            at_byte += [[text substringWithRange:NSMakeRange((NSUInteger)at, (NSUInteger)count)] lengthOfBytesUsingEncoding:NSUTF8StringEncoding];
            if (n < cap) out[n] = (uint32_t)at_byte;
            n++;
            at += count;
        }
        if (setter) CFRelease(setter);
        if (cap) out[0] = (uint32_t)ceil(widest * 64.0);
        return n;
    }
}

// Writes BGRA8 sRGB scene pixels as a PNG with the visible composer drawn at its own frame.
uint64_t wblood_ui_write_png(const uint8_t *px, size_t len, uint64_t w, uint64_t h, double scale, const uint8_t *path,
                             size_t path_len) {
    @autoreleasepool {
        if (w == 0 || h == 0 || len < w * h * 4) return 0;
        CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        CGContextRef ctx = CGBitmapContextCreate(NULL, w, h, 8, w * 4, space,
                                                 (CGBitmapInfo)kCGImageAlphaPremultipliedFirst | kCGBitmapByteOrder32Little);
        CGColorSpaceRelease(space);
        if (!ctx) return 0;
        memcpy(CGBitmapContextGetData(ctx), px, w * h * 4);
        NSScrollView *box = g_shown ? g_composers[@(g_shown)] : nil;
        if (box && !box.hidden) {
            NSRect f = box.frame;
            NSRect visible = box.contentView.bounds;
            CGContextSaveGState(ctx);
            CGContextScaleCTM(ctx, scale, scale);
            CGContextTranslateCTM(ctx, f.origin.x, f.origin.y + f.size.height);
            CGContextScaleCTM(ctx, 1, -1);
            CGContextClipToRect(ctx, CGRectMake(0, 0, f.size.width, f.size.height));
            CGContextTranslateCTM(ctx, 0, -visible.origin.y);
            NSGraphicsContext *gc = [NSGraphicsContext graphicsContextWithCGContext:ctx flipped:YES];
            [box.documentView displayRectIgnoringOpacity:visible inContext:gc];
            CGContextRestoreGState(ctx);
        }
        CGImageRef img = CGBitmapContextCreateImage(ctx);
        CGContextRelease(ctx);
        if (!img) return 0;
        NSURL *url = [NSURL fileURLWithPath:text_of(path, path_len)];
        CGImageDestinationRef out = CGImageDestinationCreateWithURL((__bridge CFURLRef)url, (__bridge CFStringRef)UTTypePNG.identifier, 1, NULL);
        BOOL ok = NO;
        if (out) {
            CGImageDestinationAddImage(out, img, (__bridge CFDictionaryRef)@{ (id)kCGImagePropertyDPIWidth : @(72 * scale),
                                                                             (id)kCGImagePropertyDPIHeight : @(72 * scale) });
            ok = CGImageDestinationFinalize(out);
            CFRelease(out);
        }
        CGImageRelease(img);
        return ok ? 1 : 0;
    }
}

// Probe only. These call the same NSTextView entry points AppKit's input system calls. Each ends with
// one pass of the run loop, as a real event does: that is what closes an undo step.
static void end_event(void) { [NSRunLoop.currentRunLoop runMode:NSDefaultRunLoopMode beforeDate:NSDate.distantPast]; }

void wblood_ui_probe_type(const uint8_t *bytes, size_t len) {
    @autoreleasepool {
        [view_for(g_shown) insertText:text_of(bytes, len) replacementRange:NSMakeRange(NSNotFound, 0)];
        end_event();
    }
}

void wblood_ui_probe_mark(const uint8_t *bytes, size_t len) {
    @autoreleasepool {
        NSString *s = text_of(bytes, len);
        [view_for(g_shown) setMarkedText:s selectedRange:NSMakeRange(s.length, 0) replacementRange:NSMakeRange(NSNotFound, 0)];
        end_event();
    }
}

uint64_t wblood_ui_probe_undo(uint64_t redo) {
    @autoreleasepool {
        WBTextView *tv = view_for(g_shown);
        [tv breakUndoCoalescing];
        if (redo ? !tv.ownUndo.canRedo : !tv.ownUndo.canUndo) return 0;
        redo ? [tv.ownUndo redo] : [tv.ownUndo undo];
        end_event();
        return 1;
    }
}

// Pastes from a private pasteboard, so the user's clipboard is never read or written.
uint64_t wblood_ui_probe_paste(const uint8_t *bytes, size_t len) {
    @autoreleasepool {
        NSPasteboard *pb = [NSPasteboard pasteboardWithUniqueName];
        [pb declareTypes:@[ NSPasteboardTypeString ] owner:nil];
        [pb setString:text_of(bytes, len) forType:NSPasteboardTypeString];
        BOOL ok = [view_for(g_shown) readSelectionFromPasteboard:pb type:NSPasteboardTypeString];
        [pb releaseGlobally];
        end_event();
        return ok ? 1 : 0;
    }
}

// Hands a synthesized key event straight to the composer. It never enters the system event stream.
void wblood_ui_probe_key(uint32_t key, uint32_t mods) {
    @autoreleasepool {
        unichar c = (unichar)key;
        NSString *s = [NSString stringWithCharacters:&c length:1];
        NSEventModifierFlags f = ((mods & MOD_CMD) ? NSEventModifierFlagCommand : 0) | ((mods & MOD_SHIFT) ? NSEventModifierFlagShift : 0) |
                                 ((mods & MOD_OPT) ? NSEventModifierFlagOption : 0) | ((mods & MOD_CTRL) ? NSEventModifierFlagControl : 0);
        NSEvent *e = [NSEvent keyEventWithType:NSEventTypeKeyDown location:NSZeroPoint modifierFlags:f timestamp:0
                                  windowNumber:g_window.windowNumber context:nil characters:s
                   charactersIgnoringModifiers:s isARepeat:NO keyCode:key == '\r' ? 36 : 0];
        WBTextView *tv = view_for(g_shown);
        if (!((mods & MOD_CMD) && [tv performKeyEquivalent:e])) {
            if (key == '\r') [tv doCommandBySelector:@selector(insertNewline:)];
            else [tv keyDown:e];
        }
        end_event();
    }
}

static CGImageRef copy_portrait_sheet(void) {
    @autoreleasepool {
        NSURL *url = [NSBundle.mainBundle URLForResource:@"Contacts" withExtension:@"png"];
        if (!url && ![NSBundle.mainBundle.bundlePath.pathExtension isEqualToString:@"app"]) {
            NSURL *root = NSBundle.mainBundle.executableURL.URLByDeletingLastPathComponent.URLByDeletingLastPathComponent;
            url = [root URLByAppendingPathComponent:@"packaging/art/Contacts.png"];
        }
        if (!url) return NULL;
        CGImageSourceRef src = CGImageSourceCreateWithURL((__bridge CFURLRef)url, NULL);
        if (!src) return NULL;
        CGImageRef sheet = CGImageSourceCreateImageAtIndex(src, 0, NULL);
        CFRelease(src);
        return sheet;
    }
}

// Two pixels inside each boundary keep a sample face from picking up its neighbour.
static CGImageRef copy_portrait(CGImageRef sheet, size_t i) {
    CGFloat w = CGImageGetWidth(sheet) / 4.0, h = CGImageGetHeight(sheet) / 4.0;
    if (MIN(w, h) <= 5 || i >= 16) return NULL;
    return CGImageCreateWithImageInRect(sheet, CGRectMake((i % 4) * w+2, (i / 4) * h+2, w-4, h-4));
}

// The expanded view uses the full square in the atlas. It is never made from the round icon.
uint64_t wblood_ui_portrait(uint64_t index, uint8_t *out, size_t capacity) {
    if (index >= 16) return 0;
    CGImageRef sheet = copy_portrait_sheet();
    if (!sheet) return 0;
    CGImageRef cell = copy_portrait(sheet, index);
    CGImageRelease(sheet);
    if (!cell) return 0;
    size_t edge = MIN(CGImageGetWidth(cell), CGImageGetHeight(cell));
    if (edge < 1 || edge > 512 || capacity < edge * edge * 4) { CGImageRelease(cell); return 0; }
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef ctx = CGBitmapContextCreate(out, edge, edge, 8, 4 * edge, space,
                                            kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    CGColorSpaceRelease(space);
    if (ctx) {
        CGContextDrawImage(ctx, CGRectMake(0, 0, edge, edge), cell);
        CGContextRelease(ctx);
    }
    CGImageRelease(cell);
    return ctx ? edge : 0;
}

uint64_t wblood_ui_photos(uint8_t *tiles, size_t capacity) {
    enum { edge = 128, bytes = 4 * edge * edge, count = 16 };
    if (capacity < bytes * count) return 0;
    @autoreleasepool {
        CGImageRef sheet = copy_portrait_sheet();
        if (!sheet) return 0;
        CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        int i = 0;
        for (; i < count; ++i) {
            CGImageRef cell = copy_portrait(sheet, i);
            if (!cell) break;
            CGContextRef ctx = CGBitmapContextCreate(tiles + i * bytes, edge, edge, 8, 4 * edge, space,
                                                      kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
            if (!ctx) { CGImageRelease(cell); break; }
            CGRect rect = CGRectMake(0, 0, edge, edge);
            CGContextClearRect(ctx, rect);
            CGContextAddEllipseInRect(ctx, rect);
            CGContextClip(ctx);
            CGContextSetInterpolationQuality(ctx, kCGInterpolationHigh);
            CGContextDrawImage(ctx, rect, cell);
            CGContextRelease(ctx);
            CGImageRelease(cell);
        }
        CGColorSpaceRelease(space);
        CGImageRelease(sheet);
        return (uint64_t)i;
    }
}

// Settings stay beside the selected local archive. Hidden tests only use an explicitly isolated
// directory. Never ask NSUserDefaults for a global setting or write the sample user's defaults.
static NSURL *wblood_private_home(void) {
    NSString *dir = NSProcessInfo.processInfo.environment[@"WBLOOD_DATA_HOME"];
    if (!dir.length) {
        if (g_offscreen) return nil;
        dir = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/WhatsBlood Offline"];
    }
    return [NSURL fileURLWithPath:dir isDirectory:YES];
}

int wblood_ui_settings_folder(void) {
    @autoreleasepool {
        const char *path = wblood_private_home().fileSystemRepresentation;
        return path ? open(path, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW) : -1;
    }
}

// Finder, not the default editor: TextEdit can turn straight quotes into curly ones, which JSON refuses.
void wblood_ui_theme_reveal(void) {
    if (g_offscreen) return;
    @autoreleasepool {
        NSURL *file = [wblood_private_home() URLByAppendingPathComponent:@"theme.json"];
        [NSWorkspace.sharedWorkspace activateFileViewerSelectingURLs:@[ file ]];
    }
}

void wblood_ui_spelling(uint64_t enabled) {
    g_spell = enabled != 0;
    for (NSScrollView *box in g_composers.allValues)
        ((WBTextView *)box.documentView).continuousSpellCheckingEnabled = g_spell;
}

static void legacy_dock_icon(BOOL dark, NSBundle *bundle) {
    static BOOL showingDark;
    if (dark == showingDark) return;
    NSImage *image = nil;
    if (dark) {
        NSURL *file = [bundle URLForResource:@"WhatsBloodDark" withExtension:@"icns"];
        if (!file) return;
        image = [[NSImage alloc] initWithContentsOfURL:file];
        if (!image.valid) return;
    }
    NSApp.applicationIconImage = image; // nil restores the original bundle icon.
    showingDark = dark;
}

void wblood_ui_dock_icon(uint64_t dark) {
    if (g_offscreen) return;
    // Newer Macs choose icon style separately from the appearance of windows.
    if (@available(macOS 26.0, *)) return;
    @autoreleasepool { legacy_dock_icon(dark != 0, NSBundle.mainBundle); }
}

void wblood_ui_badge(uint64_t n, uint64_t sound) {
    if (g_offscreen) return;
    @autoreleasepool {
        NSApp.dockTile.badgeLabel = n ? @(n).stringValue : nil;
        if (sound) NSBeep();
    }
}

uint64_t wblood_ui_new_window(uint64_t chat) {
    if (g_offscreen || !chat) return 0;
    @autoreleasepool {
        // Spawn the exact same UI binary. It inherits the offline sandbox, voice and socket
        // paths and shares the existing engine. Leave standardInput unset so the last
        // window keeps the session alive via stdin (see packaging/README.md).
        NSURL *program = [NSURL fileURLWithPath:NSProcessInfo.processInfo.arguments.firstObject];
        if (![program.lastPathComponent isEqualToString:@"WhatsBloodUI"]) return 0;
        NSTask *child = [NSTask new];
        child.executableURL = program;
        NSMutableDictionary *environment = [NSProcessInfo.processInfo.environment mutableCopy];
        environment[@"WBLOOD_OPEN_CHAT"] = @(chat).stringValue;
        child.environment = environment;
        return [child launchAndReturnError:nil] ? 1 : 0;
    }
}

static uint64_t save_export(NSString *name, UTType *type, NSString *note, const uint8_t *data, size_t n) {
    if (!type) return 2;
    NSSavePanel *panel = [NSSavePanel savePanel];
    panel.allowedContentTypes = @[type];
    panel.nameFieldStringValue = name;
    if (note) {
        panel.message = note;
        panel.extensionHidden = NO;
    }
    panel.canCreateDirectories = YES;
    if ([panel runModal] != NSModalResponseOK || !panel.URL) return 0;
    return [[NSData dataWithBytes:data length:n] writeToURL:panel.URL options:NSDataWritingAtomic error:nil] ? 1 : 2;
}

uint64_t wblood_ui_export(const uint8_t *title, size_t title_len, const uint8_t *data, size_t n) {
    if (g_offscreen) return 0;
    @autoreleasepool {
        NSString *safe = [text_of(title, title_len) stringByReplacingOccurrencesOfString:@"/" withString:@"-"];
        return save_export([safe stringByAppendingString:@".txt"], UTTypePlainText, nil, data, n);
    }
}

// Suggests `name` whole. The format is the caller's, never read out of the name.
uint64_t wblood_ui_export_markdown(const uint8_t *name, size_t name_len, const uint8_t *note, size_t note_len, const uint8_t *data, size_t n) {
    if (g_offscreen) return 0;
    @autoreleasepool {
        UTType *type = [UTType typeWithFilenameExtension:@"md" conformingToType:UTTypeText];
        return save_export(text_of(name, name_len), type, text_of(note, note_len), data, n);
    }
}

uint64_t wblood_ui_can_unlock(void) {
    if (g_offscreen) return 0;
    return [[LAContext new] canEvaluatePolicy:LAPolicyDeviceOwnerAuthentication error:nil] ? 1 : 0;
}

static LAContext *g_auth;
uint64_t wblood_ui_authenticate(const uint8_t *reason, size_t len) {
    if (g_offscreen || g_auth || !wblood_ui_can_unlock()) return 0;
    LAContext *context = [LAContext new];
    g_auth = context;
    [context evaluatePolicy:LAPolicyDeviceOwnerAuthentication localizedReason:text_of(reason,len)
                      reply:^(BOOL success, NSError *error) {
        dispatch_async(dispatch_get_main_queue(), ^{
            if (context != g_auth) return;
            g_auth = nil;
            enqueue(success ? CMD_AUTH_YES : CMD_AUTH_NO);
        });
    }];
    return 1;
}
