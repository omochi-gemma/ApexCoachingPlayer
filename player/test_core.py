import pytest
from sync_core import Mapping, Clock, Barrier, aligned


def test_mapping():
    m = Mapping([100,90,120],[5,10,20])
    assert m.clamp(-9)==-5 and m.clamp(80)==79
    assert m.local(-5)==(0,5,15)
    for i,v in enumerate(m.local(77)):
        assert m.common(i,v)==77
    assert Mapping([100]*3,[-2,3,4]).low==2
    with pytest.raises(ValueError):
        Mapping([5]*3,[0,5,0])


def test_clock():
    t = 0
    c = Clock(lambda:t)
    c.set(-10,True)
    t = 1
    c.set(c.read(),True,2)
    t = 2
    assert c.read()==2990
    c.set(c.read())
    t = 8
    assert c.read()==2990
    c.set(50)
    assert c.read()==50


def test_barrier():
    t = 0
    b = Barrier(lambda:t)
    old = b.begin(range(3),True)
    g = b.begin(range(3),False)
    b.active = 2
    b.accept(old,0)
    for i in [1,2]:
        b.accept(g,i)
    assert b.pending=={0} and not b.resume
    t = 5
    b.accept(g,0)
    assert b.expired()
    for i in range(3):
        if i==0:
            g = b.begin(range(3),True)
        b.accept(g,i)
    assert not b.pending and b.active==2


def test_limits():
    assert aligned([-50,0,-16])
    assert not aligned([-30,21,0])
    assert not aligned([51]*3)
