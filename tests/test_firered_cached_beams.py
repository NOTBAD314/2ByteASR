import sys
from pathlib import Path

import pytest
import torch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'third_party/FireRedASR2S'))
from fireredasr2s.fireredasr2.models.module.transformer_decoder import TransformerDecoder


@pytest.fixture(scope='module',autouse=True)
def bounded_torch_threads():
    before=torch.get_num_threads()
    torch.set_num_threads(1)
    try:yield
    finally:torch.set_num_threads(before)


@pytest.mark.parametrize('nbest',[1,3])
def test_cached_beam_matches_reference_after_reordering(nbest):
    torch.manual_seed(13)
    m=TransformerDecoder(1,2,0,24,3,4,32,0.).cpu()
    x=torch.randn(4,15,32)
    mask=torch.ones(4,1,15,dtype=torch.bool);mask[1,:,9:]=False
    args=dict(beam_size=3,nbest=nbest,decode_max_len=18,softmax_smoothing=1.25,length_penalty=.6)
    before=[];after=[];lengths=[]
    with torch.inference_mode():
        h=m.tgt_word_prj.register_forward_hook(lambda _,args,y:before.append(y.detach().clone()))
        old=m.train().batch_beam_search(x,mask,**args);h.remove()
        h=m.tgt_word_prj.register_forward_hook(lambda _,args,y:after.append(y.detach().clone()))
        k=m.layer_stack[1].self_attn.w_ks.register_forward_pre_hook(lambda _,args:lengths.append(args[0].shape[1]))
        new=m.eval().batch_beam_search(x,mask,**args);h.remove();k.remove()
    assert lengths and set(lengths)=={1}
    for a,b in zip(before,after):
        if a.shape!=b.shape:break
        torch.testing.assert_close(a,b,atol=2e-5,rtol=2e-5)
    for rows,expected in zip(new,old):
        for got,want in zip(rows,expected):
            assert torch.equal(got['yseq'],want['yseq'])
            torch.testing.assert_close(got['confidence'],want['confidence'],equal_nan=True)


def test_finished_sample_retires_while_other_beams_continue():
    m=TransformerDecoder(1,2,0,12,0,1,8,0.).eval();sizes=[]
    class Head(torch.nn.Module):
        def forward(self,x):
            sizes.append(len(x))
            logits=x.new_full((len(x),12),-12.)
            logits[:,3]=4
            if len(sizes)==1:logits[:3,2]=10
            if len(sizes)>=8:logits[:,2]=10
            return logits
    m.tgt_word_prj=Head()
    rows=m.batch_beam_search(torch.zeros(2,100,8),torch.ones(2,1,100),beam_size=3,length_penalty=.6)
    assert sizes==[6]+[3]*7 and all(r[0]['decode_stop']=='eos' for r in rows)


def test_no_eos_or_repeating_music_has_a_physical_limit():
    m=TransformerDecoder(1,2,0,40,0,1,8,0.).eval()
    class Head(torch.nn.Module):
        t=0
        def forward(self,x):
            self.t+=1;y=x.new_full((len(x),40),-60.);y[:,4+self.t%28]=10;return y
    m.tgt_word_prj=Head()
    row=m.batch_beam_search(torch.zeros(1,200,8),torch.ones(1,1,200),beam_size=3)[0][0]
    assert row['decode_stop']=='length_limit' and row['decode_steps']==160


def test_language_model_state_follows_beam_parents():
    torch.manual_seed(231)
    m=TransformerDecoder(1,2,0,16,2,2,16,0.)
    enc=torch.randn(2,12,16);mask=torch.ones(2,1,12,dtype=torch.bool)
    class LM:
        eos_id=2
        def init_hidden(self,enc,n):
            return (enc.new_zeros(1,n,1),enc.new_zeros(1,n,1))
        def forward_model(self,tok,hidden):
            h=(hidden[0]+tok.reshape(1,-1,1)+hidden[1])%16
            scores=enc.new_zeros(len(tok),1,16).scatter_(2,h.transpose(0,1).long(),2.)
            return scores,(h,hidden[0])
    kw=dict(beam_size=3,nbest=2,decode_max_len=10,elm=LM(),elm_weight=.2,length_penalty=.6)
    with torch.inference_mode():
        before=m.train().batch_beam_search(enc,mask,**kw)
        after=m.eval().batch_beam_search(enc,mask,**kw)
    for a,b in zip(before,after):
        for first,second in zip(a,b):
            assert torch.equal(first['yseq'],second['yseq'])
            torch.testing.assert_close(first['confidence'],second['confidence'],equal_nan=True)


def test_repeating_unfinished_group_is_marked_for_recheck():
    m=TransformerDecoder(1,2,0,12,0,1,8,0.).eval()
    class Head(torch.nn.Module):
        def forward(self,x):
            y=x.new_full((len(x),12),-40.)
            y[:,4:7]=x.new_tensor([9.,8.,7.])
            return y
    m.tgt_word_prj=Head()
    r=m.batch_beam_search(torch.zeros(1,400,8),torch.ones(1,1,400),beam_size=3)[0][0]
    assert r['decode_stop']=='degenerate' and r['decode_steps']==128
