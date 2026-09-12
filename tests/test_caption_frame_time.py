from fractions import Fraction
import pytest
from twobyteasr.caption_frame_time import ass_frame_ms,observed_frame_ms


@pytest.mark.parametrize('rate',[Fraction(24),Fraction(30),Fraction(60),Fraction(60000,1001)])
@pytest.mark.parametrize('start,end',[(0,1000),(1000,2000),(1001,2000),(1100,2000),(900,2000),(999,1001)])
def test_ass_events_keep_exact_media_frame_membership(rate,start,end):
    ass_start=ass_frame_ms(start,rate);ass_end=ass_frame_ms(end,rate)
    for index in range(int(rate*2)+2):
        pts=index*1000/rate
        assert (start<=pts<end)==(ass_start<=pts<ass_end),(pts,start,end,ass_start,ass_end)


def test_microsecond_ipc_rounding_does_not_drop_5994_frame():
    rate=Fraction(60000,1001)
    assert observed_frame_ms(1017.683,rate)==Fraction(61061,60)
    assert observed_frame_ms(1000,Fraction(60))==1000


def test_same_endpoint_is_shared_but_real_one_ms_gap_stays_empty():
    rate=Fraction(60)
    assert ass_frame_ms(1000,rate)==1000
    assert ass_frame_ms(1001,rate)==1010
    assert not (ass_frame_ms(1001,rate)<=1000<ass_frame_ms(2000,rate))
