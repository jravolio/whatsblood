# Make WhatsBlood look the way you like

On the Mac, one text file, `theme.json`, changes the colors, fonts, text size, spacing and layout of the window. Without it, WhatsBlood keeps its original look.

Custom looks need WhatsBlood 0.4.0 or later. The app from the [disk image](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood.dmg) is enough. Version 0.3.0 does not have them, so update if **Custom look** is missing from Settings.

## Start with Slate

[Compare Slate with the original inbox in light and dark](https://github.com/jravolio/whatsblood/blob/main/docs/screenshots/README.md#try-slate).

1. Open **Settings › Appearance › Custom look** (**Configurações › Aparência › Visual personalizado**).
2. Choose **Use Slate and show in Finder** (**Usar Slate e mostrar no Finder**). Slate keeps previews, fits more chats and increases message text from 13 to 15 points. If you already have a file, choose **Show the file in Finder** to edit it.
3. Open `theme.json` in a plain text editor. Try changing `message_size` from `15` to `16` and save. The open window changes right away.

The file is in `~/Library/Application Support/WhatsBlood Offline/`. If you set `WBLOOD_DATA_HOME`, it is in that folder instead.

Every setting is optional. This is a complete file:

```json
{
  "layout": { "sidebar_width": 360 },
  "text": { "message_size": 16, "message_line": 23 }
}
```

## Ready-made examples

Slate is built into the app. All five files are in `examples/themes` in the full [Mac kit](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood-macOS-arm64.zip) and in the [repository](https://github.com/jravolio/whatsblood/tree/main/examples/themes). The disk image contains only the app.

| File in `examples/themes` | What it changes | Good for | What you give up |
|---|---|---|---|
| [slate.json](../examples/themes/slate.json) | Blue accents, shorter rows and larger messages | Everyday use with previews | Smaller photos |
| [original.json](../examples/themes/original.json) | Keeps the original look | Tweaking one setting at a time | Nothing |
| [compact-inbox.json](../examples/themes/compact-inbox.json) | One line per chat, small photos, tight bubbles | Many chats at once | No message previews and smaller click targets |
| [reading-room.json](../examples/themes/reading-room.json) | Larger serif messages in a narrow column, on paper colors | Long messages | Fewer messages on screen |
| [night-harbor.json](../examples/themes/night-harbor.json) | A dark list on the right, large photos and square bubbles | Seeing the chat list as a separate panel | Fewer chats and less room for the conversation |

To switch to another example without losing edits, choose **Show the file in Finder**, then **Go back to the original look** in WhatsBlood. The app keeps a numbered backup. Copy the example into the same folder and rename the copy to `theme.json`. If Finder asks to replace an existing file, cancel and use **Go back to the original look** again first.

## Go back

Choose **Go back to the original look** on the same Settings page. WhatsBlood keeps your file as `theme-old-1.json`, or the next free number. To restore it, move it back to `theme.json` when that name is free.

## When something is wrong

WhatsBlood uses the whole file or none of it. If there is a mistake, the last look that worked stays on and the Custom look page says what to fix, such as `layout.sidebar_width has to be between 260 and 480.` After a restart there is no earlier look to keep, so the original one shows until the file is fixed.

The file is refused when:

- the JSON has a mistake. The page gives the line and column. A comma after the last item is the usual cause, and JSON has no comments
- a setting has an unknown name or a value outside its limits
- a font is not installed
- text would be hard to read. Its contrast has to be at least 4.5 to 1 against what is behind it, or 2.5 for `text_disabled` and 3 for `outgoing_played`. Light and dark both have to pass, and `text` also has to work on the built-in bubble colors and in Settings
- it is empty, larger than 32 KB, a link, or not an ordinary file of yours

The file holds only numbers, switches, colors and font names. It cannot run code, open a path or load anything from the internet.

## Settings

Sizes are in points. `version` is `1` and can be left out. `name` is what Settings shows, up to 60 bytes.

### `layout`

| Setting | Values | Original | |
|---|---|---|---|
| `sidebar_side` | `"left"`, `"right"` | `"left"` | Side of the chat list |
| `sidebar_width` | 260 to 480 | 320 | Above 320, the list narrows when the conversation would have less than 480 |
| `header_height` | 44 to 72 | 56 | Top of both columns |
| `row_height` | 32 to 112 | 69 | Each chat. It grows if the photo or text needs more |
| `row_preview` | `true`, `false` | `true` | Second line, with the last message |
| `row_dividers` | `true`, `false` | `true` | Lines between chats |
| `row_margin` | 0 to 24 | 16 | Space beside each row |
| `row_radius` | 0 to 20 | 8 | Corners of the selected row |
| `avatar_size` | 20 to 64 | 48 | Photos in the list |
| `conversation_width` | 480 to 1600 | Full width | Centers the messages and reply in a column |
| `message_width` | 280 to 900 | 540 | Widest a bubble gets |
| `message_gap` | 0 to 16 | 4 | Between messages from the same person |
| `group_gap` | 4 to 40 | 12 | When the person changes |
| `bubble_radius` | 0 to 20 | 12 | Bubble corners |
| `bubble_tails` | `true`, `false` | `true` | The point on the first bubble |
| `bubble_padding_x` | 6 to 24 | 12 | Inside a bubble, at the sides |
| `bubble_padding_y` | 3 to 20 | 8 | Inside a bubble, above and below |
| `wallpaper` | `true`, `false` | `true` | The drawing behind messages |
| `wallpaper_strength` | 0 to 3 | 1 | How strong the drawing is |

### `text`

| Setting | Values | Original | |
|---|---|---|---|
| `font` | Family name | `""` | The chat list and conversation header |
| `message_font` | Family name | `""` | Messages and the reply you are writing |
| `title_size` | 12 to 22 | 14 | Column titles |
| `name_size` | 11 to 22 | 14 | Names in the list |
| `preview_size` | 10 to 20 | 13 | Previews and times in the list |
| `message_size` | 11 to 28 | 13 | Messages and the reply |
| `message_line` | 14 to 48 | 16 | Line height of messages. Left out, it follows `message_size`. It grows if the text needs more |

Use a font's family name as Font Book shows it, such as `"Avenir Next"`. `""` is the Mac's own font.

### `light` and `dark`

Each has its own colors, written as `"#RRGGBB"`. Any you leave out keep the original value. **Settings › Appearance** still decides which of the two is used.

| Color | Where |
|---|---|
| `background` | Behind the chat list and panels |
| `conversation` | Behind the messages |
| `bar` | Conversation header and reply bar |
| `incoming_bubble` | Messages from others. This color has to work with all eight sender colors in group chats. |
| `outgoing_bubble`, `outgoing_detail`, `outgoing_accent`, `outgoing_played` | Your messages, their time, their links and buttons, and the played part of a voice message |
| `text`, `text_secondary`, `text_tertiary`, `text_disabled` | Text, from strongest to faintest |
| `accent` | Links and unread times |
| `primary_button`, `primary_button_text` | Send and record |
| `badge`, `badge_text` | Unread counts |
| `selected`, `selected_text` | The open chat |
| `search_field`, `reply_field`, `button`, `profile_button`, `floating` | Fields, round buttons, your profile and floating panels. Suggestions use `text`, `text_secondary` and `accent` on `floating`. |
| `divider` | Lines |
| `tint`, `tint_text` | Selected filters |
| `highlight` | Words found by search, and notices |
| `picked_message` | The message you picked |

Put a `sidebar` group inside `light` or `dark` to color the chat list by itself. It takes the same names except `conversation`, `bar`, `reply_field`, `picked_message` and the bubble colors. When the list goes from light to dark, or the reverse, set its text, `selected`, `selected_text`, `accent` and `highlight` too.

```json
{
  "light": {
    "accent": "#A8430F",
    "sidebar": { "background": "#F2F2F2" }
  }
}
```

## Themes for one chat

The bubble and wallpaper choices in **Settings › Appearance** and in each chat still work, and win over the file's. That includes showing the drawing in one chat when the file has `"wallpaper": false`. Everything else in the file applies to every chat.

## What stays the same

- Settings and menus keep the Mac's own font.
- Message times keep their size.
- Buttons, fields and symbols keep their size and place.
