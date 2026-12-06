<div align="center">

<img src="docs/assets/readme/icon.png" width="96" alt="2ByteASR character icon: a purple-haired girl with rabbit ears">

# 2ByteASR · 兔白字幕

### Free subtitle software: transcribe, proofread, translate, edit and export in one place

Runs on Windows and Mac. Local transcription can run offline after the models are downloaded.

[Download 1.1.1](#download) · [Features](#features) · [FAQ](#faq) · [User guide](docs/product-guide.en.md)

**English** · [中文](README.md) · [日本語](README_JA.md) · [한국어](README_KO.md)

</div>

<img src="docs/assets/readme/workbench-en.webp" width="100%" alt="The subtitle studio in the Cream / Green theme: caption list on the left, an animated film with English and Chinese subtitles in the middle, and one subtitle track per character on the timeline">

<sub>Sample film: [Sprite Fright](https://studio.blender.org/films/sprite-fright/) © Blender Foundation · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)</sub>

## Features

| Transcribe | Proofread | Translate | Edit | Export |
| :---: | :---: | :---: | :---: | :---: |
| Local or cloud | Compare models | Bilingual subtitles | Split by word | Subtitles or video |

<table>
<tr>
<td colspan="2" valign="top">
<img src="docs/assets/readme/feature-review-en.webp" width="100%" alt="Review mode: MOSS wrote 虚迷 and FireRed wrote 须弥 for the same line; picking FireRed updates the subtitle">

**Models wrote it differently? Click the right one**<br>
Differences are highlighted, and you can see which model wrote what.
</td>
</tr>
<tr>
<td width="50%" valign="top">
<img src="docs/assets/readme/feature-razor-en.webp" width="100%" alt="The razor stops between “If I have to hear” and “the Latin name” and splits the subtitle in two">

**The razor only cuts between words**<br>
No word gets cut in half, and the translation splits with it.
</td>
<td width="50%" valign="top">
<img src="docs/assets/readme/feature-translate-en.webp" width="100%" alt="During playback the preview shows the English line and its Chinese translation">

**Bilingual subtitles in one click**<br>
Uses your own text AI. Double-click to fill in any line it missed.
</td>
</tr>
<tr>
<td width="50%" valign="top">
<img src="docs/assets/readme/feature-style-en.webp" width="100%" alt="Hovering cards in the motion library plays a preview; applying an effect lights up the subtitle word by word">

**Dozens of subtitle animations**<br>
Hover to preview, drag to change the duration.
</td>
<td width="50%" valign="top">
<img src="docs/assets/readme/feature-link-en.webp" width="100%" alt="Link download window with Video + subtitles, Video only, Audio only and Subtitles only">

**Paste a link to download**<br>
Get YouTube and Bilibili videos together with their subtitles.
</td>
</tr>
<tr>
<td width="50%" valign="top">
<img src="docs/assets/readme/workshop-en.webp" width="100%" alt="Model workshop listing MOSS, FireRedASR2, Qwen3-ASR and other models with languages, accuracy, speed and install buttons">

**Model workshop: pick a model, install in one click**<br>
Compare languages, accuracy and speed side by side.
</td>
<td width="50%" valign="top">
<img src="docs/assets/readme/glossary-en.webp" width="100%" alt="Glossary with built-in game term libraries, entries grouped by character and skill">

**Term library: character names spelled right**<br>
Comes with term libraries for several games, and you can add your own.
</td>
</tr>
</table>

<img src="docs/assets/readme/mg-more-en.webp" width="100%" alt="Also: speaker tracks (one track per speaker), track mixer (even loudness in one click), batch processing (edit each video as it finishes), usage log (every API cost recorded), 15 themes and 11 UI languages">

## Why the subtitles are accurate

<img src="docs/assets/readme/mg-accuracy-en.webp" width="100%" alt="Recognition flow: the glossary goes to the models first; three models transcribe, time every word and cross-check; when model A writes “Sue Mary” and the other two write “Sumeru”, it is fixed to Sumeru automatically; when the other two disagree on “Paimon”, the line waits for you in Review mode">

## What AI does, and what it doesn't

<img src="docs/assets/readme/mg-ai-en.webp" width="100%" alt="Three panels show a suggested subtitle split, a highlighted proofreading correction, and a toggle and speech bubbles for translation and Tubai">

## Ask Tubai

The bunny in the corner of the studio answers questions about the app. Ask “How do I translate subtitles?” and she shows you where it is and can take you there. With a text AI connected, she can also check your subtitles, fix a line, or replace a word across the whole project. She asks before changing anything, and every change can be undone.

## Who it's for

| You're working on | Try this |
| --- | --- |
| Game streams and VODs | One track per speaker, a term library for character names, danmaku to find highlights |
| Foreign-language videos | Paste a link, transcribe, translate, export bilingual subtitles |
| Interviews, podcasts, lectures | Time an existing script, remove pauses in one go |
| Videos that already have subtitles | Import SRT / ASS to fix, translate and restyle; no models needed |

## Download

| Your computer | Download 1.1.1 |
| --- | --- |
| Windows 10 1809 or later, 64-bit | [2ByteASR-Setup-1.1.1.exe](https://github.com/NOTBAD314/2ByteASR/releases/download/v1.1.1/2ByteASR-Setup-1.1.1.exe) (about 1166 MB) |
| Apple silicon Mac, macOS 14 or later | [2ByteASR-1.1.1-macos-arm64-Setup.dmg](https://github.com/NOTBAD314/2ByteASR/releases/download/v1.1.1/2ByteASR-1.1.1-macos-arm64-Setup.dmg) (about 592 MB, experimental) |

[What's new](https://github.com/NOTBAD314/2ByteASR/releases/tag/v1.1.1) · [GitCode mirror](https://gitcode.com/Notbad314/2ByteASR/releases/tag/v1.1.1) · [Install guide](docs/product-guide.en.md#installing-on-windows) · [Linux Docker](README.docker.md)

Already installed? On Windows, click “Check for updates” in the app. On Mac, install over the old version. Your projects and settings stay.

**Three steps to start:** choose how to transcribe → drag a video onto the home page and click “Start subtitles” → edit in the studio and export. Want a test drive first? Open “Help → Beginner tutorial”; no models needed.

## FAQ

<details>
<summary><b>Is it free?</b></summary>

Yes. No paid features, no sign-up. Only cloud transcription and AI features use your own account, billed by that provider.

</details>

<details>
<summary><b>What data is sent to online services?</b></summary>

Local transcription does not send audio to a cloud transcription service. Cloud transcription sends the audio it needs to the provider you choose. What a text AI feature sends to your configured service depends on the feature and settings, such as subtitle text for translation or messages to Tubai.

If you enable the screen-viewing permission in Tubai, it can send a screenshot of 2ByteASR's own windows to a model that supports images when needed. Capture is limited to 2ByteASR. Images you paste or drag into the chat can also be sent with your message to a model that supports images, even with screen viewing turned off.

</details>

<details>
<summary><b>Will it run on my computer?</b></summary>

| Your computer | Recommended |
| --- | --- |
| Windows with an NVIDIA GPU | Local: speakers separated, three models compared |
| Windows without an NVIDIA GPU | Cloud, or the light local option on CPU |
| Apple silicon Mac | Local or cloud; 16 GB of memory or more recommended |

Models download the first time you transcribe; the NVIDIA high-quality set is about 11 GB. See [Choosing a recognition route](docs/product-guide.en.md#choosing-a-recognition-route).

</details>

<details>
<summary><b>Windows says “Unknown publisher”?</b></summary>

The installers aren't code-signed, so the system warns you. You can check the files against SHA256SUMS on the release page.

</details>

## Support and feedback

- Like it? You can support the author on [Afdian](https://afdian.com/a/2byteasr).
- Found a problem? Open an [issue](https://github.com/NOTBAD314/2ByteASR/issues) with your version and a screenshot.
- Chat: [Discord](https://discord.gg/PSuTx9XfV) · QQ group 1124254900
- The code is [GPL-3.0](LICENSE). Subtitles and videos you make with it are yours. Third-party components: [notices](THIRD_PARTY_NOTICES.md).
- More: [User guide](docs/product-guide.en.md) · [API setup](docs/api-setup/README.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)
