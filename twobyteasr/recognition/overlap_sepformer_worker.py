"""Offline CPU SepFormer worker for SpeechBrain sepformer-whamr16k.

The worker loads only the pinned tensors, never code/YAML from the model
directory.  Output order is deliberately unspecified: a caller must match
both sources to independent solo speech, or retain them for manual review.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

_WEIGHTS = {
    "encoder": "31d23d395a408b887b8f6ac01e477f00bcba27f95785426359fb52d52f1dc6ed",
    "decoder": "2d959cb46de5b15f008bf5476cf7c19bc680b310c7e10883e3eddfdbde533cb8",
    "masknet": "e5fb8c690668e5d1bbbc9a8256974577093a09cd08e845e9f30024fdd33472ce",
}


def separate(model_dir: Path, signal):
    import torch
    import torchaudio

    torch.set_num_threads(4)
    if not hasattr(torchaudio, "list_audio_backends"):
        torchaudio.list_audio_backends = lambda: ["soundfile"]
    from speechbrain.inference.separation import SepformerSeparation
    from speechbrain.lobes.models.dual_path import Decoder, Dual_Path_Model, Encoder, SBTransformerBlock

    def block():
        return SBTransformerBlock(num_layers=8, d_model=256, nhead=8, d_ffn=1024, dropout=0,
                                  use_positional_encoding=True, norm_before=True)

    modules = {
        "encoder": Encoder(kernel_size=16, out_channels=256),
        "masknet": Dual_Path_Model(in_channels=256, out_channels=256, num_layers=2,
                                   intra_model=block(), inter_model=block(), K=250, num_spks=2,
                                   norm="ln", linear_layer_after_inter_intra=False,
                                   skip_around_intra=True),
        "decoder": Decoder(in_channels=256, out_channels=1, kernel_size=16, stride=8, bias=False),
    }
    for name, module in modules.items():
        path = model_dir / (name + ".ckpt")
        if path.stat().st_size > 120_000_000:
            raise ValueError("oversize checkpoint")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != _WEIGHTS[name]:
            raise ValueError("unexpected sepformer-whamr16k checkpoint")
        module.load_state_dict(torch.load(BytesIO(raw), map_location="cpu", weights_only=True))
        del raw
    separator = SepformerSeparation(modules=modules, hparams={"num_spks": 2}, run_opts={"device": "cpu"})
    with torch.inference_mode():
        return separator.separate_batch(torch.from_numpy(signal)[None, :])[0].T.contiguous().numpy()


def main():
    import numpy as np
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    root = args.manifest.parent
    request = json.loads(args.manifest.read_text(encoding="utf-8"))
    if request["version"] != 1 or request["sample_rate"] != 16000:
        raise ValueError("SepFormer requires 16 kHz mono PCM")
    signal = np.load(root / "mixture.npy", allow_pickle=False)
    if signal.shape != (request["samples"],) or not 160 <= len(signal) <= 16000 * 20:
        raise ValueError("invalid SepFormer window length")
    np.save(root / "tracks.npy", separate(args.model_dir, signal), allow_pickle=False)


if __name__ == "__main__":
    main()
