from controller import Controller


class Fake:
    length = 3000
    error = ''
    blocked = False

    def __init__(self, path):
        self.seeks = 0

    def seek(self,g,t,rate):
        self.g = g
        self.goal = t
        self.seeks += 1

    def frame(self,t,buffer):
        if not self.blocked:
            return self.g,t,None


def ready():
    c = Controller('abc',Fake)
    c.tick()
    c.tick()
    c.tick()
    c.review((100,200,300))
    c.tick()
    assert c.state=='PAUSED'
    return c


def test_switch_during_seek():
    c = ready()
    c.seek(10,True)
    old = c.bar.generation
    c.seek(200)
    c.slots[0].g = old
    c.select(2)
    c.tick()
    assert c.bar.pending=={0} and not c.frames and c.t==200
    c.slots[0].g += 1
    c.tick()
    assert c.state=='PLAYING' and c.active==2
    assert [s.goal for s in c.slots]==[300,400,500]


def test_stall_recovers():
    c = ready()
    c.toggle()
    c.slots[1].blocked = True
    c.tick()
    assert c.state=='SYNC_WAIT' and not c.clock.playing and not c.frames
    before = c.t
    c.select(1)
    c.slots[1].blocked = False
    c.tick()
    assert c.state=='PLAYING' and c.t==before and c.waits==1


def test_failed_seek():
    c = ready()
    c.slots[2].blocked = True
    c.seek(-500,True)
    c.tick()
    assert c.t==-100
    c.bar.deadline = 0
    c.tick()
    assert c.state=='ERROR' and 'C' in c.error and not c.frames


def test_decode_failure():
    c = ready()
    c.slots[1].error = 'decode'
    c.tick()
    assert c.state=='ERROR' and 'B' in c.error and not c.want
