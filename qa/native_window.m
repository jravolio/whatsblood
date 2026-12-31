// Exercise the AppKit path with a real, never-ordered-in NSWindow. The Blood probe covers the
// scene and the Metal renderer. This harness supplies only the shell's window and wake-up hooks.
#import "../desktop/native.m"
#include "../desktop/settings_io.c"
#define REQUIRE(test) do { if (!(test)) { fprintf(stderr, "Line %d failed: %s\n", __LINE__, #test); exit(1); } } while(0)

static NSWindow *hostWindow;
static int wakes;
void *blood_mac_nswindow(uint64_t host) {
    REQUIRE(host == 1);
    return (__bridge void *)hostWindow;
}
uint64_t blood_ui_post_event(uint64_t host, uint64_t kind, uint64_t mods, int64_t a, int64_t b) {
    REQUIRE(host == 1 && kind == WBLOOD_WAKE_KIND);
    wakes++;
    return 1;
}

// Same full-size content and unified title bar as ui.SurfaceMode.Standard.
static void make_window(void) {
    [NSApplication sharedApplication];
    [NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];
    NSRect rect = NSMakeRect(0, 0, 1180, 760);
    NSWindowStyleMask mask = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
        NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable | NSWindowStyleMaskFullSizeContentView;
    hostWindow = [[NSWindow alloc] initWithContentRect:rect styleMask:mask
                              backing:NSBackingStoreBuffered defer:NO];
    hostWindow.releasedWhenClosed = NO;
    hostWindow.titlebarAppearsTransparent = YES;
    hostWindow.titleVisibility = NSWindowTitleHidden;
    hostWindow.toolbarStyle = NSWindowToolbarStyleUnified;
    hostWindow.toolbar = [[NSToolbar alloc] initWithIdentifier:@"wblood.test"];
    hostWindow.toolbar.displayMode = NSToolbarDisplayModeIconOnly;
    hostWindow.contentView = [[NSView alloc] initWithFrame:rect];
    hostWindow.contentView.wantsLayer = YES;
    [hostWindow setContentSize:rect.size];
    REQUIRE(wblood_ui_init(1, 0, rect.size.width, rect.size.height));
    REQUIRE(!hostWindow.visible && !NSApp.active);
}

static CGFloat check_geometry(CGFloat width, CGFloat height, BOOL dark) {
    hostWindow.appearance = [NSAppearance appearanceNamed:dark ? NSAppearanceNameDarkAqua : NSAppearanceNameAqua];
    [hostWindow setContentSize:NSMakeSize(width,height)];
    [hostWindow.contentView.superview layoutSubtreeIfNeeded];
    REQUIRE(NSWidth(hostWindow.contentView.bounds) == width && NSHeight(hostWindow.contentView.bounds) == height);
    CGFloat edge = 0;
    for (NSWindowButton key = NSWindowCloseButton; key <= NSWindowZoomButton; ++key) {
        NSButton *btn = [hostWindow standardWindowButton:key];
        REQUIRE(btn);
        NSRect rect = [btn convertRect:btn.bounds toView:hostWindow.contentView];
        REQUIRE(NSMinY(rect) >= height - 52);
        edge = MAX(edge,NSMaxX(rect));
    }
    CGFloat side = MAX(320,MIN(width * 0.31,372));
    for (NSString *title in @[@"Conversas", @"Pesquisar", @"Chats", @"Search"]) {
        NSFont *font = [NSFont systemFontOfSize:15 weight:NSFontWeightSemibold];
        CGFloat titleWidth = [title sizeWithAttributes:@{NSFontAttributeName:font}].width;
        REQUIRE(edge + 6 <= (side - titleWidth) / 2);
    }
    wblood_ui_composer_style(14,19,dark,0x151515,0x606060,0x127B4C);
    wblood_ui_composer_place(1,side+28,height-37.5,width-side-100,19,(const uint8_t *)"Marina",6);
    wblood_ui_focus_composer(1);
    REQUIRE(wblood_ui_composer_focused());
    REQUIRE(!wblood_ui_window_active());
    NSScrollView *box = g_composers[@1];
    REQUIRE(NSContainsRect(g_holder.bounds, box.frame));
    REQUIRE(fabs(NSMinY(box.frame)-18.5)<1 && NSWidth(box.frame)>250);
    REQUIRE([view_for(1).accessibilityLabel isEqualToString:@"Marina"]);
    REQUIRE(!hostWindow.visible && !NSApp.active);
    return edge;
}

static int drain_sends(void) {
    int count = 0;
    for (uint64_t cmd; (cmd = wblood_ui_take_command());) if (cmd==CMD_SEND) count++;
    return count;
}

// NSApp's private event queue, never a global key or a foreground activation.
static void press_return(NSEventModifierFlags flags, BOOL again) {
    NSEvent *event = [NSEvent keyEventWithType:NSEventTypeKeyDown location:NSZeroPoint modifierFlags:flags
        timestamp:NSProcessInfo.processInfo.systemUptime windowNumber:hostWindow.windowNumber context:nil
        characters:@"\r" charactersIgnoringModifiers:@"\r" isARepeat:again keyCode:36];
    [NSApp postEvent:event atStart:YES];
    NSEvent *own = [NSApp nextEventMatchingMask:NSEventMaskKeyDown untilDate:[NSDate dateWithTimeIntervalSinceNow:0.3]
                                        inMode:NSDefaultRunLoopMode dequeue:YES];
    REQUIRE(own != nil && own.keyCode == 36 && own.windowNumber == hostWindow.windowNumber);
    REQUIRE((own.modifierFlags & NSEventModifierFlagShift)==flags);
    [hostWindow sendEvent:own];
    REQUIRE(!hostWindow.visible && !NSApp.active);
}

// A drop as AppKit describes it, with only what the composer asks of one.
@interface FakeDrop : NSObject
@property(strong) NSPasteboard *draggingPasteboard;
@property(weak) id draggingSource;
@property NSDragOperation draggingSourceOperationMask;
@end
@implementation FakeDrop
@end

// Every fixture is a private pasteboard of this process, released at the end. The person's
// clipboard is never touched.
static NSMutableArray<NSPasteboard *> *fixtures;
static NSPasteboard *private_board(void) {
    NSPasteboard *pb = [NSPasteboard pasteboardWithUniqueName];
    if (!fixtures) fixtures = [NSMutableArray array];
    [fixtures addObject:pb];
    return pb;
}

static NSPasteboard *board_of(NSArray<id<NSPasteboardWriting>> *objects) {
    NSPasteboard *pb = private_board();
    [pb clearContents];
    REQUIRE([pb writeObjects:objects]);
    return pb;
}

static NSPasteboard *board_typed(NSArray<NSPasteboardType> *types, NSData *data) {
    NSPasteboard *pb = private_board();
    [pb declareTypes:types owner:nil];
    for (NSPasteboardType t in types)
        REQUIRE([t isEqualToString:NSPasteboardTypeString] ? [pb setString:@"Olá" forType:t] : [pb setData:data forType:t]);
    return pb;
}

static int drain_offers(void) {
    int count = 0;
    for (uint64_t cmd; (cmd = wblood_ui_take_command());) if (cmd==CMD_OFFER) count++;
    return count;
}

static uint64_t take_offer(uint64_t *chat, NSPasteboard **kept) {
    uint64_t info[2] = { 0, 0 };
    uint8_t name[256];
    uint64_t kind = wblood_ui_offer_take(info, 2, name, sizeof name);
    *chat = info[0];
    NSString *board = [[NSString alloc] initWithBytes:name length:info[1] encoding:NSUTF8StringEncoding];
    *kept = board.length ? [NSPasteboard pasteboardWithName:board] : nil;
    return kind;
}

static void check_offers(void) {
    drain_offers();
    WBTextView *tv = view_for(1);
    NSURL *plan = [NSURL fileURLWithPath:@"/private/tmp/wblood-offer/Plano de viagem.pdf"], *other = [NSURL fileURLWithPath:@"/private/tmp/wblood-offer/b.txt"];
    // The composer only carries a picture's bytes. clips.m decodes it.
    NSData *png = [@"picture bytes" dataUsingEncoding:NSUTF8StringEncoding];
    uint64_t chat;
    NSPasteboard *kept;
    // Words stay a paste of words, even beside a picture.
    REQUIRE(!offer_from(1, board_typed(@[ NSPasteboardTypeString ], nil)));
    REQUIRE(!offer_from(1, board_of(@[ @"file:///private/tmp/wblood-offer/b.txt" ])));
    REQUIRE(!offer_from(1, board_typed(@[ NSPasteboardTypeString, NSPasteboardTypePNG ], png)));
    REQUIRE(drain_offers()==0 && take_offer(&chat, &kept)==OFFER_NOTHING && chat==0);
    // One file goes to a private pasteboard, and nothing else is kept.
    REQUIRE(offer_from(1, board_of(@[ plan ])) && drain_offers()==1);
    REQUIRE(take_offer(&chat, &kept)==OFFER_FILE && chat==1 && kept && ![kept.name isEqualToString:NSPasteboardNameGeneral]);
    NSArray *urls = [kept readObjectsForClasses:@[ NSURL.class ] options:nil];
    REQUIRE(urls.count==1 && [[urls.firstObject path] isEqualToString:plan.path]);
    REQUIRE(take_offer(&chat, &kept)==OFFER_NOTHING);
    wblood_ui_offer_release();
    REQUIRE(g_offer_board==nil);
    REQUIRE(offer_from(1, board_of(@[ plan, other ])) && take_offer(&chat, &kept)==OFFER_MANY && !kept);
    NSPasteboardItem *one = [NSPasteboardItem new], *two = [NSPasteboardItem new];
    REQUIRE([one setData:png forType:NSPasteboardTypePNG] && [two setData:png forType:NSPasteboardTypePNG]);
    REQUIRE(offer_from(1, board_of(@[ one, two ])) && take_offer(&chat, &kept)==OFFER_MANY && !kept);
    // A picture without words is kept as it came. The newest offer replaces one not yet taken.
    REQUIRE(offer_from(2, board_of(@[ plan ])) && offer_from(1, board_typed(@[ NSPasteboardTypeTIFF ], png)));
    REQUIRE(drain_offers()==1 && take_offer(&chat, &kept)==OFFER_PICTURE && chat==1);
    REQUIRE([[kept dataForType:NSPasteboardTypeTIFF] isEqualToData:png] && ![kept availableTypeFromArray:@[ NSPasteboardTypeFileURL ]]);
    wblood_ui_offer_release();
    // The edit sheet's text view and a half-typed accent never take a file.
    REQUIRE(![view_for(UINT64_MAX) takesFiles] && ![view_for(2) takesFiles] && [tv takesFiles]);
    [tv setMarkedText:@"´" selectedRange:NSMakeRange(1,0) replacementRange:NSMakeRange(NSNotFound,0)];
    REQUIRE(tv.hasMarkedText && ![tv takesFiles]);
    [tv unmarkText];
    REQUIRE([tv.acceptableDragTypes containsObject:NSPasteboardTypeFileURL] && [tv.acceptableDragTypes containsObject:NSPasteboardTypePNG]);
    REQUIRE([tv.registeredDraggedTypes containsObject:NSPasteboardTypeFileURL] && [tv.registeredDraggedTypes containsObject:NSPasteboardTypeTIFF]);
    // A drop: accepted as a copy, offered once and never inserted as text.
    NSString *before = tv.string.copy;
    FakeDrop *drop = [FakeDrop new];
    drop.draggingPasteboard = board_of(@[ plan ]);
    drop.draggingSourceOperationMask = NSDragOperationMove;
    REQUIRE([tv draggingEntered:(id<NSDraggingInfo>)drop]==NSDragOperationNone);
    drop.draggingSourceOperationMask = NSDragOperationCopy;
    REQUIRE([tv draggingEntered:(id<NSDraggingInfo>)drop]==NSDragOperationCopy && [tv draggingUpdated:(id<NSDraggingInfo>)drop]==NSDragOperationCopy);
    REQUIRE([tv prepareForDragOperation:(id<NSDraggingInfo>)drop] && [tv performDragOperation:(id<NSDraggingInfo>)drop]);
    [tv concludeDragOperation:(id<NSDraggingInfo>)drop];
    REQUIRE(!tv.droppingFile && [tv.string isEqualToString:before]);
    REQUIRE(drain_offers()==1 && take_offer(&chat, &kept)==OFFER_FILE && chat==1);
    wblood_ui_offer_release();
    for (NSPasteboard *pb in fixtures) [pb releaseGlobally];
    REQUIRE(!hostWindow.visible && !NSApp.active);
}

// What `chat`'s editor draws, through the same call as a snapshot: the box around it in pixels at 2x and
// the colour of its most solid pixel.
static NSRect drawn(uint64_t chat, uint32_t *color) {
    enum { W = 740, H = 38 };
    static uint8_t px[W * H * 4];
    memset(px, 0, sizeof px);
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef ctx = CGBitmapContextCreate(px, W, H, 8, W * 4, space, (CGBitmapInfo)kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    CGColorSpaceRelease(space);
    REQUIRE(ctx);
    CGContextTranslateCTM(ctx, 0, H);
    CGContextScaleCTM(ctx, 2, -2);
    NSGraphicsContext *gc = [NSGraphicsContext graphicsContextWithCGContext:ctx flipped:YES];
    [view_for(chat) displayRectIgnoringOpacity:composer_for(chat).contentView.bounds inContext:gc];
    CGContextRelease(ctx);
    int left = W, right = -1, top = H, bottom = -1, most = 0;
    for (int y = 0; y < H; y++) for (int x = 0; x < W; x++) {
        const uint8_t *p = px + (y * W + x) * 4;
        if (p[3] < 32) continue;
        left = MIN(left, x); right = MAX(right, x); top = MIN(top, y); bottom = MAX(bottom, y);
        if (p[3] > most) { most = p[3]; *color = (uint32_t)p[0] << 16 | (uint32_t)p[1] << 8 | p[2]; }
    }
    return right < 0 ? NSZeroRect : NSMakeRect(left, top, right - left + 1, bottom - top + 1);
}

static void place_hint(uint64_t chat, const char *hint) {
    wblood_ui_composer_place(chat, 348, 475, 370, 19, (const uint8_t *)hint, strlen(hint));
}

// Only the empty reply of a linked chat shows its hint, and nothing can read it as typed words.
static void check_hint(void) {
    enum { SAMPLE = 7 };
    const uint32_t ink = 0x151515, faint = 0x606060;
    uint32_t color = 0;
    uint8_t out[64];
    wblood_ui_composer_style(14, 19, 0, ink, faint, 0x127B4C);
    wblood_ui_spelling(0);
    for (NSNumber *other in @[ @(SAMPLE), @(EDITOR) ]) {
        place_hint(other.unsignedLongLongValue, "Message");
        REQUIRE(NSIsEmptyRect(drawn(other.unsignedLongLongValue, &color)));
    }
    place_hint(LIVE_EDITOR, "Message");
    WBTextView *tv = view_for(LIVE_EDITOR);
    NSRect hint = drawn(LIVE_EDITOR, &color);
    REQUIRE(!NSIsEmptyRect(hint) && color == faint);
    REQUIRE(tv.string.length == 0 && wblood_ui_composer_text(LIVE_EDITOR, out, sizeof out) == 0);
    REQUIRE([tv.accessibilityLabel isEqualToString:@"Message"] && ![tv.accessibilityValue length] && !tv.accessibilityPlaceholderValue.length);
    // The same word typed lands on the same pixels, in the ink.
    [tv insertText:@"Message" replacementRange:NSMakeRange(NSNotFound, 0)];
    REQUIRE(NSEqualRects(drawn(LIVE_EDITOR, &color), hint) && color == ink);
    // A space or a half-typed accent is already something typed.
    wblood_ui_composer_set(LIVE_EDITOR, (const uint8_t *)" ", 1);
    REQUIRE(NSIsEmptyRect(drawn(LIVE_EDITOR, &color)));
    wblood_ui_composer_set(LIVE_EDITOR, NULL, 0);
    [tv setMarkedText:@"´" selectedRange:NSMakeRange(1, 0) replacementRange:NSMakeRange(NSNotFound, 0)];
    REQUIRE(tv.hasMarkedText && NSWidth(drawn(LIVE_EDITOR, &color)) < NSWidth(hint) / 2);
    wblood_ui_composer_set(LIVE_EDITOR, NULL, 0);
    REQUIRE(NSEqualRects(drawn(LIVE_EDITOR, &color), hint) && color == faint);
    // Going offline and changing the look reach an editor that is already there.
    place_hint(LIVE_EDITOR, "Draft message");
    REQUIRE(NSWidth(drawn(LIVE_EDITOR, &color)) > NSWidth(hint) && [tv.accessibilityLabel isEqualToString:@"Draft message"]);
    wblood_ui_composer_style(14, 19, 1, 0xF7F8F8, 0x9C9C9C, 0x28C467);
    REQUIRE(!NSIsEmptyRect(drawn(LIVE_EDITOR, &color)) && color == 0x9C9C9C);
    wblood_ui_composer_drop(LIVE_EDITOR);
    wblood_ui_composer_drop(SAMPLE);
    wblood_ui_composer_drop(EDITOR);
    wblood_ui_spelling(1);
    wblood_ui_composer_style(14, 19, 0, ink, faint, 0x127B4C);
    place_hint(1, "Marina");
    wblood_ui_focus_composer(1);
    REQUIRE(!hostWindow.visible && !NSApp.active);
}

// Exercise the macOS 15 fallback even on a Mac that normally uses the system icon catalog.
static void check_dock_icon(void) {
    NSBundle *app = [NSBundle bundleWithURL:[NSURL fileURLWithPath:@"build/WhatsBlood.app" isDirectory:YES]];
    REQUIRE(app != nil);
    // AppKit reuses one NSImage for the icon, so compare what it draws.
    NSData *original = NSApp.applicationIconImage.TIFFRepresentation;
    legacy_dock_icon(YES, app);
    NSData *dark = NSApp.applicationIconImage.TIFFRepresentation;
    REQUIRE(dark.length && ![dark isEqualToData:original]);
    legacy_dock_icon(NO, app);
    REQUIRE([NSApp.applicationIconImage.TIFFRepresentation isEqualToData:original]);
    REQUIRE(!hostWindow.visible && !NSApp.active);
}

int main(void) {
    @autoreleasepool {
        make_window();
        check_dock_icon();
        CGFloat edge = check_geometry(1180,760,NO);
        check_geometry(820,520,YES);
        check_geometry(1440,900,NO);
        for (int i=0; i<12; ++i) check_geometry(820+25*i,520+15*i,i%2);
        WBTextView *first = view_for(1);
        [first insertText:@"São Paulo 🇧🇷" replacementRange:NSMakeRange(NSNotFound,0)];
        first.selectedRange = NSMakeRange(4,5);
        wblood_ui_composer_place(2,348,475,370,19,NULL,0);
        [view_for(2) insertText:@"Água" replacementRange:NSMakeRange(NSNotFound,0)];
        wblood_ui_composer_place(1,348,475,370,19,NULL,0);
        REQUIRE(NSEqualRanges(first.selectedRange,NSMakeRange(4,5)));
        REQUIRE([first.string isEqualToString:@"São Paulo 🇧🇷"]);
        REQUIRE([view_for(2).string isEqualToString:@"Água"]);
        // Suggestions and forwarded messages retain the selection's text. Emoji are inline.
        NSScrollView *editor = composer_for(1);
        NSPoint center = NSMakePoint(NSMidX(editor.frame),NSMidY(editor.frame));
        REQUIRE([[g_holder hitTest:center] isDescendantOf:editor]);
        wblood_ui_composer_place(0,0,0,0,0,NULL,0);
        REQUIRE(editor.hidden && ![[g_holder hitTest:center] isDescendantOf:editor]);
        wblood_ui_composer_place(1,348,475,370,19,NULL,0);
        REQUIRE(!editor.hidden);
        wblood_ui_focus_composer(1);
        REQUIRE(wblood_ui_composer_focused());
        REQUIRE(wblood_ui_composer_insert(1,(const uint8_t *)"💚",strlen("💚"),1));
        REQUIRE([first.string isEqualToString:@"São Paulo💚 🇧🇷"]);
        first.selectedRange = NSMakeRange(4,5);
        REQUIRE(wblood_ui_composer_insert(1,(const uint8_t *)"encaminhada",11,2));
        REQUIRE([first.string isEqualToString:@"São Paulo💚 🇧🇷\nencaminhada"]);
        REQUIRE([view_for(2).string isEqualToString:@"Água"]);
        wblood_ui_spelling(0);
        REQUIRE(!first.continuousSpellCheckingEnabled && !view_for(2).continuousSpellCheckingEnabled);
        wblood_ui_spelling(1);
        REQUIRE(first.continuousSpellCheckingEnabled);
        NSString *dir = NSProcessInfo.processInfo.environment[@"WBLOOD_DATA_HOME"];
        REQUIRE([dir.lastPathComponent hasPrefix:@"wblood-window."]);
        const char *json = "{\"name\":\"Café\",\"theme\":\"light\"}";
        uint8_t saved[65536];
        REQUIRE(!wblood_ui_settings_load(saved,sizeof(saved)));
        REQUIRE(wblood_ui_settings_stamp()==0);
        REQUIRE(wblood_ui_settings_lock()==1);
        REQUIRE(wblood_ui_settings_lock()==0);
        REQUIRE(wblood_ui_settings_save((const uint8_t *)json,strlen(json)));
        uint64_t stamp = wblood_ui_settings_stamp();
        REQUIRE(stamp!=0);
        wblood_ui_settings_unlock();
        REQUIRE(wblood_ui_settings_lock()==1);
        REQUIRE(wblood_ui_settings_save((const uint8_t *)json,strlen(json)));
        REQUIRE(wblood_ui_settings_stamp()!=stamp);
        wblood_ui_settings_unlock();
        REQUIRE(!wblood_ui_settings_load(saved,8));
        REQUIRE(wblood_ui_settings_load(saved,sizeof(saved))==strlen(json));
        REQUIRE(!memcmp(saved,json,strlen(json)));
        memset(saved + strlen(json),' ',sizeof(saved) - strlen(json));
        REQUIRE(wblood_ui_settings_lock());
        REQUIRE(wblood_ui_settings_save(saved,sizeof(saved)));
        REQUIRE(!wblood_ui_settings_save(saved,sizeof(saved)+1));
        wblood_ui_settings_unlock();
        memset(saved,0,sizeof(saved));
        REQUIRE(wblood_ui_settings_load(saved,sizeof(saved))==sizeof(saved));
        REQUIRE(saved[sizeof(saved)-1]==' ' && !memcmp(saved,json,strlen(json)));
        first.selectedRange=NSMakeRange(first.string.length,0);
        REQUIRE(drain_sends()==0);
        press_return(NSEventModifierFlagShift, NO);
        REQUIRE(drain_sends()==0 && [first.string hasSuffix:@"\n"]);
        press_return(0, NO);
        REQUIRE(drain_sends()==1);
        // A Return held since the welcome page repeats into the composer. Only a new press sends.
        NSString *draft = first.string.copy;
        for (int i=0; i<3; ++i) press_return(0, YES);
        REQUIRE(drain_sends()==0 && [first.string isEqualToString:draft]);
        press_return(NSEventModifierFlagShift, YES);
        REQUIRE(drain_sends()==0 && [first.string isEqualToString:[draft stringByAppendingString:@"\n"]]);
        press_return(0, NO);
        REQUIRE(drain_sends()==1);
        REQUIRE(wakes>0 && !hostWindow.visible && !NSApp.active);
        check_hint();
        check_offers();
        printf("{\"geometry_checks\":15,\"buttons_right_pt\":%.1f,\"isolated_selection\":true,"
               "\"shift_return_newline\":true,\"return_sends\":1,\"visible\":false,"
               "\"settings_roundtrip\":true,\"inline_emoji\":true,\"empty_reply_hint\":true,\"forward_preserves_draft\":true}\n",edge);
    }
    return 0;
}
