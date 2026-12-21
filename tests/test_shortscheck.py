import csv
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from shortscheck import csv_safe, inspect_metadata, visible_dimensions

SCRIPT = Path(__file__).resolve().parents[1] / 'shortscheck.py'

class MetadataTests(unittest.TestCase):
    def test_rotated_portrait(self):
        self.assertEqual(visible_dimensions({'width':1920,'height':1080,
                         'side_data_list':[{'rotation':-90}]}),(1080,1920))

    def test_duration_and_silence(self):
        meta = {'format':{'duration':'35.2'},
                'streams':[{'codec_type':'video','codec_name':'h264',
                            'width':1080,'height':1920, 'avg_frame_rate':'0/0',
                            'r_frame_rate':'30000/1001'}]}
        a = inspect_metadata(Path('example.mp4'),meta,35)
        self.assertEqual(a.status,'REVIEW')
        self.assertEqual(a.fps,29.97)
        self.assertIn('No audio track',a.problems[1])
        self.assertEqual(inspect_metadata(Path('example.mp4'),meta,36,True).status,'PASS')

    def test_cover_art_is_not_video(self):
        self.assertEqual(inspect_metadata(Path('cover.mp4'),{'streams':[{
            'codec_type':'video','disposition':{'attached_pic':1}}]}).status,'ERROR')

    def test_csv_formula_escaped(self):
        self.assertEqual(csv_safe('  =1+1.mp4'),"'  =1+1.mp4")
        self.assertEqual(csv_safe('v1.mp4'),'v1.mp4')

@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),
                    'requires ffmpeg and ffprobe')
class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.fixture = Path(cls.tmp.name) / 'fixture.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=black:s=1080x1920:r=30',
                        '-f','lavfi','-i','sine=frequency=440:sample_rate=44100',
                        '-t','0.25','-c:v','libx264','-threads','1','-c:a','aac',
                        str(cls.fixture)],check=True,timeout=20)

    def test_batch_valid_invalid_and_corrupt(self):
        with tempfile.TemporaryDirectory() as f:
            folder = Path(f)
            shutil.copyfile(self.fixture,folder/'good.mp4')
            (folder/'corrupt.mp4').write_bytes(b'not a video')
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=black:s=640x360',
                            '-t','0.25','-c:v','libx264','-threads','1',str(folder/'wide.mp4')],
                           check=True,timeout=20)
            proc = subprocess.run([sys.executable,str(SCRIPT),str(folder)],
                                  capture_output=True,text=True,timeout=20)
            self.assertEqual(proc.returncode,1,proc.stderr)
            with (folder/'shortscheck-report.csv').open(encoding='utf-8-sig',newline='') as fd:
                rows={row['file']:row for row in csv.DictReader(fd)}
            self.assertEqual(rows['good.mp4']['status'],'PASS')
            self.assertEqual(rows['corrupt.mp4']['status'],'ERROR')
            self.assertEqual(rows['wide.mp4']['status'],'REVIEW')
            self.assertIn('No audio track',rows['wide.mp4']['notes'])

    def test_watch_detects_new_export_and_rechecks_replacement(self):
        with tempfile.TemporaryDirectory() as f:
            folder=Path(f)
            report=folder/'shortscheck-report.csv'
            item=folder/'new export.mp4'
            with subprocess.Popen([sys.executable,str(SCRIPT),str(folder),'--watch','--interval','0.1'],
                                  stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as proc:
                try:
                    shutil.copyfile(self.fixture,item)
                    self.wait_for(report,'PASS')
                    item.write_bytes(b'damaged')
                    self.wait_for(report,'ERROR')
                finally:
                    proc.terminate()

    def wait_for(self,path,status):
        end=time.monotonic()+8
        while time.monotonic()<end:
            if path.exists() and status in path.read_text(encoding='utf-8-sig'):
                return
            time.sleep(.05)
        self.fail(f'watch did not report {status}')
