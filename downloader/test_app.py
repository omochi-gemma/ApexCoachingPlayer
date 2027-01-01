import os
os.environ['QT_QPA_PLATFORM']='offscreen'
from app import Window,QApplication
import jobs
from jobs import *
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
import threading,json,shutil,time
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from functools import partial

app = QApplication([])
url = 'https://youtu.be/abcdefghijk'


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = create(tmp.name,'練習 一')
        self.j = Job('A',youtube(url),self.folder,1080,60,True)

    def test_url(self):
        self.assertEqual(youtube(url),youtube('https://www.youtube.com/live/abcdefghijk?si=test'))
        for bad in ['https://youtube.com.example.com/watch?v=abcdefghijk','file:///bad','https://youtu.be/b']:
            with self.assertRaises(ValueError):
                youtube(bad)

    def test_protect(self):
        with self.assertRaises(FileExistsError):
            create(str(self.folder.parent),self.folder.name)
        path = self.folder/'Player_A.mp4'
        path.write_bytes(b'original')
        Worker([self.j]).run()
        self.assertEqual(path.read_bytes(),b'original')
        self.assertEqual(self.j.state,'失敗')

    def test_retry(self):
        b = Job('B',url,self.folder,480,30,False)
        w = Worker([self.j,b])
        def fake(args,cwd,line):
            if '-m' in args:
                line('INFO|3|id|320x240|30')
                (cwd/'work.mp4').write_bytes(b'test')
                if cwd == self.j.work:
                    line('Skipping fragment 2')
        w.execute = fake
        w.run()
        self.assertEqual(self.j.state,'失敗')
        self.assertFalse((self.folder/'Player_A.mp4').exists())
        self.assertIn('簡易',b.state)
        old = self.j.work
        w.jobs = [self.j]
        w.run()
        self.assertNotEqual(old,self.j.work)
        self.assertTrue((old/'work.mp4').exists())

    def test_stop(self):
        w = Worker([self.j])
        with patch('jobs.command',return_value=[PY,'-c','import time;time.sleep(60)']):
            w.start()
            time.sleep(.6)
            w.requestInterruption()
            self.assertTrue(w.wait(7000))
            self.assertEqual(self.j.state,'中断')

    def test_gui(self):
        win = Window()
        win.show()
        self.assertTrue(win.worker.wait(10000))
        app.processEvents()
        self.assertTrue(win.go.isEnabled())
        self.assertIn('20',win.version.text())
        self.assertTrue(win.full.isChecked())
        win.close()

    def test_local(self):
        def ff(*args):
            sp.run([str(FF/'ffmpeg.exe'),'-v','error','-f','lavfi','-i',*args],cwd=self.folder,
                   check=True,env=environment())
        ff('testsrc2=size=320x240:rate=30:duration=3','-c:v','libx264','v.mp4')
        ff('sine=duration=3','-c:a','aac','a.m4a')
        server = ThreadingHTTPServer(('127.0.0.1',0),partial(SimpleHTTPRequestHandler,directory=str(self.folder)))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        base = 'http://127.0.0.1:%d/'%server.server_port
        data = dict(id='test',title='local',duration=3,extractor='generic',extractor_key='Generic',
                    webpage_url=base,formats=[
            dict(format_id='v',url=base+'v.mp4',height=240,width=320,fps=30,vcodec='avc1',acodec='none',ext='mp4'),
            dict(format_id='a',url=base+'a.m4a',vcodec='none',acodec='mp4a',ext='m4a')])
        file = self.folder/'info.json'
        file.write_text(json.dumps(data))
        w = Worker([self.j])
        w.log.connect(print)
        with patch('jobs.command',return_value=command(self.j)[:-1]+['--load-info-json',str(file)]):
            w.run()
        self.assertEqual(self.j.state,'検証完了')
        path = self.folder/'Player_A.mp4'
        import verify
        with patch.dict(os.environ,environment()):
            with self.assertRaises(ValueError):
                verify.verify(path,45,480,30,False)
            with self.assertRaises(ValueError):
                verify.verify(path,3,480,15,False)
        self.assertIn('PROG|',(self.j.work/'run.log').read_text(encoding='utf8'))
    def test_resume(self):
        w = Worker([self.j])
        def interrupt(args,cwd,line):
            if '-m' in args:
                line('INFO|3|v+a|320x240|30')
                (cwd/'work.mp4').write_bytes(b'ok')
            else:
                raise InterruptedError()
        w.execute = interrupt
        w.run()
        self.assertEqual(self.j.state,'中断')
        self.assertFalse((self.folder/'Player_A.mp4').exists())
        calls = []
        w.execute = lambda args,cwd,line: calls.append(args)
        w.run()
        self.assertEqual(len(calls),1)
        self.assertIn('-u',calls[0])
        self.assertEqual(self.j.state,'検証完了')

    def test_auth(self):
        w = Worker([self.j])
        w.execute = lambda args,cwd,line: line('ERROR: Sign in to confirm')
        with self.assertRaisesRegex(ValueError,'アクセス制限'):
            w.process(self.j)

    def test_update(self):
        active = self.folder/'active.txt'
        with patch.object(jobs,'APP',self.folder), patch.object(jobs,'ACTIVE',active):
            w = Worker(update=True)
            w.execute = lambda args,cwd,line,*rest: line('2026.12.12')
            w.tools()
            previous = active.read_text()
            def fail(*args):
                raise RuntimeError()
            w.execute = fail
            with self.assertRaises(RuntimeError):
                w.tools()
            self.assertEqual(active.read_text(),previous)

    def test_timestamp(self):
        import verify
        with patch.object(verify.s,'Popen',return_value=sp.Popen(
                [PY,'-c',"print('0,0');print('0.50,0.50')"],stdout=sp.PIPE)):
            with self.assertRaisesRegex(ValueError,'PTS'):
                verify.packets('dummy',0)

