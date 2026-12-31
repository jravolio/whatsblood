# WhatsBlood on Mac

[Back to the project](../../README.md) · [App guide](../GUIDE.md) · [Reproduce the screenshots](../../desktop/PROBES.md#readme-captures)

These full-window snapshots use the English interface and synthetic data. The voice recording screen shows a simulated recording. No microphone was used.

## Start with the welcome screen

Pick a landscape, then take a tour or open the sample chats. The [first launch guide](../GUIDE.md#first-launch) covers the other choices. These images come from a source build. The 0.4.1 downloads have no **Connect WhatsApp** button. [Light](welcome-light.png) · [Dark](welcome-dark.png)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="welcome-dark.png">
  <img src="welcome-light.png" width="100%" alt="Start with the welcome screen in WhatsBlood on macOS">
</picture>

## Read the risks before linking

A source build can link this Mac with a QR code or use a wacli folder. The page says that WhatsApp could ban your account and that chats are saved without encryption. Read [the whole guide](../GUIDE.md#connect-whatsapp-on-mac) before you choose. [Light](link-light.png) · [Dark](link-dark.png)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="link-dark.png">
  <img src="link-light.png" width="100%" alt="Link this Mac page in WhatsBlood on macOS, with the ban warning above the QR code and wacli folder buttons">
</picture>

## Read linked chats

A linked account has its own list and conversation. Attachments show only their type and caption. Every chat in this image is invented, and no account was connected. [Light](linked-light.png) · [Dark](linked-dark.png)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="linked-dark.png">
  <img src="linked-light.png" width="100%" alt="A linked inbox in WhatsBlood on macOS with invented chats, a quoted reply and unread messages">
</picture>

[Watch a 19-second Mac recording](connect-wacli-folder-dark.webp) of opening a wacli folder, replying and getting an answer. It shows the real app window, kept hidden during the test, with the real connector worker and bundled helper. The test supplies the selected folder in place of the system panel and simulates the running sync. The account and chats are invented. Nothing contacted WhatsApp, so this doesn’t show a delivered message.

## Review a suggestion

A proposed reply sits above your own text. The CLI can check its status while you decide what to do. [Light](draft-light.png) · [Dark](draft-dark.png)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="draft-dark.png">
  <img src="draft-light.png" width="100%" alt="Review a suggestion in WhatsBlood on macOS">
</picture>

## Search across conversations

Choose a result to open the matching message in context. [Light](search-light.png) · [Dark](search-dark.png)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="search-dark.png">
  <img src="search-light.png" width="100%" alt="Search across conversations in WhatsBlood on macOS">
</picture>

## Browse by date

Pick a month, then jump to a day without scrolling through the entire chat. [Light](daysYear-light.png) · [Dark](daysYear-dark.png)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="daysYear-dark.png">
  <img src="daysYear-light.png" width="100%" alt="Browse by date in WhatsBlood on macOS">
</picture>

## Review a voice note

Pause, play back, resume or discard a recording before sending it locally. [Light](reviewVoice-light.png) · [Dark](reviewVoice-dark.png)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="reviewVoice-dark.png">
  <img src="reviewVoice-light.png" width="100%" alt="Review a voice note in WhatsBlood on macOS">
</picture>

## Open a profile photo

Open the contact photo at full size and zoom in. The portraits in the sample archive are generated. [Light](picture-light.png) · [Dark](picture-dark.png)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="picture-dark.png">
  <img src="picture-light.png" width="100%" alt="Open a profile photo in WhatsBlood on macOS">
</picture>

## Change the appearance

Choose a default chat theme and adjust animation settings. [Light](appearance-light.png) · [Dark](appearance-dark.png)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="appearance-dark.png">
  <img src="appearance-light.png" width="100%" alt="Change the appearance in WhatsBlood on macOS">
</picture>

## Try Slate

Open **Settings › Appearance › Custom look** to try [Slate](../CUSTOMIZATION.md#start-with-slate). In this window the chat list fits ten full rows with previews. Message text goes from 13 to 15 points.

| Original | Slate |
|---|---|
| [![Original inbox in light mode](inbox-light.png)](inbox-light.png) | [![Slate inbox in light mode](slate-light.png)](slate-light.png) |
| [![Original inbox in dark mode](inbox-dark.png)](inbox-dark.png) | [![Slate inbox in dark mode](slate-dark.png)](slate-dark.png) |

Use the Custom look panel to find `theme.json` or switch back and keep a copy of your edits. [Light](custom-look-light.png) · [Dark](custom-look-dark.png)

## Export your writing style

Choose **Export writing style** in the chat menu for one conversation or in **Settings › Chats** for patterns you use across chats. The [writing style guide](../VOICE.md) explains how to keep your own rules when you refresh a profile.

| One chat | All chats |
|---|---|
| [![Chat menu in light mode](voice-chat-light.png)](voice-chat-light.png) | [![Chats settings in light mode](voice-chats-light.png)](voice-chats-light.png) |
| [![Chat menu in dark mode](voice-chat-dark.png)](voice-chat-dark.png) | [![Chats settings in dark mode](voice-chats-dark.png)](voice-chats-dark.png) |
