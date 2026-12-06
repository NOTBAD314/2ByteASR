# 2ByteASR: installation, models, and advanced use

## Which file to download

Open the official [GitHub Releases page](https://github.com/NOTBAD314/2ByteASR/releases). Pick the newest public, non-prerelease entry that provides an installer for your platform. Windows and macOS may have different current versions. Check the release notes for system requirements and open **Assets** to find the installer. If the newest release covers only one platform, follow its download notes or look down the release list for the other platform.

| Your computer | Installer in Assets |
| --- | --- |
| Windows (64-bit x64) | The Windows Setup `.exe` |
| Mac with Apple silicon (M series) | The experimental macOS `arm64` `.dmg` |

## Installing on Windows

1. Download the Windows Setup `.exe` using [Which file to download](#which-file-to-download). If its release provides `SHA256SUMS.txt`, take it from that same release. In PowerShell in the download folder, run `Get-FileHash -Algorithm SHA256 -LiteralPath ".\your-downloaded-setup.exe"` with the actual filename and compare the result with the entry for that file.
2. Run the installer and open 2ByteASR from the Start menu or desktop shortcut.

## Installing on Mac (experimental)

1. Download the Apple silicon `arm64` `.dmg` using [Which file to download](#which-file-to-download). If its release provides `SHA256SUMS.txt`, take it from that same release. In Terminal in the download folder, run `shasum -a 256 "./your-downloaded-installer.dmg"` with the actual filename and compare the result with the entry for that file.
2. Open the DMG and drag 2ByteASR into Applications.
3. If macOS blocks the unnotarized app, verify the download first, then follow [Apple's instructions for opening the app](https://support.apple.com/en-us/102445).

## First launch

1. Launch 2ByteASR.
2. Open Model Workshop to download the selected model weights and prepare their runtime environments.
3. For online services, enter the account details or API key for your provider.
4. Import video or audio, choose your recognition setup, and start generating subtitles.

The default theme is Deep Grape. Change the color scheme in Appearance settings.

## Choosing models

Transcription, character and word timing, and text review serve different purposes. Combine them to suit your language, hardware, and available services.

| Role | Purpose | Common options |
| --- | --- | --- |
| Main transcription | Turns speech into text, with speaker identification where supported by the model | MOSS, SenseVoice, Whisper |
| Character and word timing | Locates boundaries for segmentation and timing adjustments | FireRedASR2-AED, Paraformer, standalone aligners |
| Text review | Compares candidates to check misrecognized words, names, and context | Qwen3-ASR, local or online review options |

Check each model's requirements in Model Workshop. SenseVoice supports CPU processing; MOSS, FireRedASR2-AED, Qwen3-ASR 1.7B, and Qwen3-ForcedAligner use NVIDIA CUDA. Once the models are downloaded, local recognition can run offline.

Enable AI sentence segmentation, text proofreading, terminology search, subtitle design, and clip analysis as needed. Online services use your own account or API key and follow your provider's billing terms; the relevant media or text is sent to the selected service.

## Input and output

| Use | Formats |
| --- | --- |
| Video input | MP4, MOV, MKV, WebM, FLV, AVI |
| Audio input | MP3, WAV, M4A, FLAC, AAC |
| Subtitle import in Studio | SRT, ASS |
| Subtitle and transcript output | SRT, ASS, TXT, JSON, separate speaker tracks |
| Video output | MP4, MKV, MOV |

Select subtitles and clips in Studio, adjust text, timing, styles, and video, then export the format you need. Save your project to continue editing later.

## Run and build from source

From the repository directory on Windows, prepare the environment and start the app:

```powershell
.\setup_environment.bat
.\.venv-main\Scripts\python.exe quick_start.py
```

See the [contribution guide](../CONTRIBUTING.md) for development and testing, and [source scope](../SOURCE_ONLY_SCOPE.md) / [build instructions](../BUILD_FROM_SOURCE.md) for external dependencies and missing inputs. A complete build from this tree has not been verified.

## Reporting issues

Include your version, model, steps to reproduce, and screenshots in an [issue](https://github.com/NOTBAD314/2ByteASR/issues).

[Back to the product overview](../README_EN.md) · [Interface and feature tour](product-demo.en.md) · [Third-party components](../THIRD_PARTY_NOTICES.md)
