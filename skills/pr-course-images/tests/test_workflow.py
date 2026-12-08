import copy
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

SPEC=importlib.util.spec_from_file_location('workflow',Path(__file__).parents[1]/'scripts'/'workflow.py')
w=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(w)

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.project=self.root/'saved.prproj';self.project.write_bytes(b'saved project')
        self.srt=self.root/'edited.srt';self.srt.write_text('1\n00:00:10,000 --> 00:00:15,000\n布施\n\n2\n00:00:30,000 --> 00:00:35,000\n譬喻\n',encoding='utf-8')
        self.base={'project_path':str(self.project),'sequence_id':'seq-A','timebase_ticks':'10160640000','zero_point_ticks':'0','end_ticks':str(100*w.TPS),'width':16,'height':9,'tracks':[{'type':'video','index':0,'id':'1','name':'讲者','muted':False,'locked':False,'clips':[]},{'type':'audio','index':0,'id':'1','name':'音频','muted':False,'locked':False,'clips':[]}],'capabilities':{'overwrite':True,'import_files':True,'auto_track_creation':False},'caption_tracks_included':False}
        self.m,self.s=w.init('测试课',self.srt,self.base,self.root)
        self.snap=copy.deepcopy(self.base);self.snap['tracks'].insert(1,{'type':'video','index':1,'id':'2','name':self.s['track_name'],'muted':False,'locked':False,'clips':[]})
        w.bind(self.s,self.snap)
        w.captions(self.s,{'kind':'sequence_export','caption_layer':'native_captions','srt_sha256':w.filehash(self.srt),'snapshot_sha256':w.digest(self.base),'independent_captions_visible':True,'cut_boundaries_checked':True,'reviewer':'test','method':'fixture','anchors':[1,2,3]})
        self.rows=[{'start_ms':10000,'end_ms':14000,'topic_end_ms':15000,'cue_ids':[1],'topic':'布施','reason':'specific scene','prompt':'scene one'},{'start_ms':30000,'end_ms':34000,'topic_end_ms':35000,'cue_ids':[2],'topic':'譬喻','reason':'different scene','prompt':'scene two'}]
        w.plan(self.s,self.rows)
        def chunk(tag,data):return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data)&0xffffffff)
        self.png=self.root/'tool.png';self.png.write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',16,9,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+b'\x88'*48)*9))+chunk(b'IEND',b''))
        self.inspection={'visually_checked':True,'no_text':True,'caption_safe':True,'notes':'test fixture only'}

    def generate(self):
        w.next_image(self.s,self.snap);w.register(self.s,self.m,self.png,self.inspection)

    def saved_backup(self):
        w.prepare_save(self.s,self.snap);self.s['pending']['request_resolved']=True
        w.record_save(self.s,{'saved':True,'snapshot':self.snap});w.backup(self.s,self.m,self.snap)

    def test_sample_gate_and_pending_gate(self):
        w.next_image(self.s,self.snap)
        with self.assertRaisesRegex(ValueError,'unresolved'):w.next_image(self.s,self.snap)
        w.register(self.s,self.m,self.png,self.inspection)
        with self.assertRaisesRegex(ValueError,'sample-only'):w.next_image(self.s,self.snap)
        w.confirm(self.s,'这张风格可以');w.next_image(self.s,self.snap)

    def test_count_cap_and_override(self):
        with self.assertRaisesRegex(ValueError,'cap'):w.plan(self.s,[self.rows[0]]*16)
        with self.assertRaisesRegex(ValueError,'override'):w.init('over',self.srt,self.base,self.root,16)
        p,s=w.init('over',self.srt,self.base,self.root,16,'用户要求16张');self.assertEqual(s['max_images'],16)

    def test_semantic_bounds_gaps_and_frame_precision(self):
        for bad in ({'end_ms':16000},{'start_ms':14000,'end_ms':14000},{'end_ms':110000,'topic_end_ms':120000}):
            rows=copy.deepcopy(self.rows);rows[0].update(bad)
            with self.assertRaises(ValueError):w.plan(self.s,rows)
        rows=copy.deepcopy(self.rows);rows[1]['start_ms']=14000
        with self.assertRaisesRegex(ValueError,'gap'):w.plan(self.s,rows)
        rows[1]['start_ms']=14040
        with self.assertRaisesRegex(ValueError,'gap'):w.plan(self.s,rows)
        # More than 2^53 ticks, no float conversion, upward/downward frame rounding.
        ms=123456789
        tick=int(w.frame_ticks(ms,'8475667200',True));self.assertGreater(tick,2**53)
        self.assertEqual(tick%8475667200,0);self.assertGreaterEqual(tick*1000,ms*w.TPS)
        self.assertLess((tick-8475667200)*1000,ms*w.TPS)

    def test_caption_source_and_burned_in_block(self):
        e=copy.deepcopy(self.s['caption_evidence']);e['kind']='source_srt'
        with self.assertRaisesRegex(ValueError,'source SRT'):w.captions(self.s,e)
        e['kind']='sequence_export';e['independent_captions_visible']=False
        with self.assertRaisesRegex(ValueError,'burned-in'):w.captions(self.s,e)

    def test_new_track_not_renamed_existing(self):
        base=copy.deepcopy(self.base);base['tracks'].insert(1,{'type':'video','index':1,'id':'2','name':'empty existing','muted':False,'locked':False,'clips':[]})
        _,s=w.init('rename',self.srt,base,self.root)
        changed=copy.deepcopy(base);changed['tracks'][1]['name']=s['track_name']
        with self.assertRaisesRegex(ValueError,'differs'):w.bind(s,changed)

    def existing_track_fixture(self):
        snap=copy.deepcopy(self.base)
        for i in range(1,4):
            snap['tracks'].insert(i,{'type':'video','index':i,'id':str(i+1),'name':'V'+str(i+1),'muted':False,'locked':False,'clips':[]})
        m,s=w.init('existing',self.srt,snap,self.root)
        return m,s,snap

    def test_bind_existing_v3_cli_and_resume(self):
        m,s,snap=self.existing_track_fixture();snapshot=self.root/'snapshot.json'
        snapshot.write_text(json.dumps(snap),encoding='utf-8')
        result=subprocess.run([sys.executable,str(w.HERE/'workflow.py'),'bind-existing','--manifest',str(m),'--snapshot',str(snapshot),'--track-index','2','--quote','可以在V3轨中新增'],capture_output=True,text=True,encoding='utf-8',env=dict(w.os.environ,PYTHONIOENCODING='utf-8'))
        self.assertEqual(result.returncode,0,result.stderr);s=w.read(m)
        self.assertEqual((s['track_name'],s['track_id'],s['track_index']),('V3','3',2))
        self.assertEqual(s['existing_track_authorization']['quote'],'可以在V3轨中新增')
        self.assertEqual(json.loads(result.stdout)['snapshot_sha256'],w.digest(s['baseline']))
        self.assertEqual([t['name'] for t in s['baseline']['tracks']],['讲者','V2','V4','音频'])
        self.assertEqual(w.fresh(s,snap)['index'],2)
        # Future images are permitted only on the selected target.
        changed=copy.deepcopy(snap);changed['tracks'][2]['clips']=[{'id':'image'}]
        self.assertEqual(w.fresh(s,changed)['clips'],[{'id':'image'}])
        for i in (0,1,3,4):
            changed=copy.deepcopy(snap);changed['tracks'][i]['clips']=[{'id':'unexpected'}]
            with self.assertRaisesRegex(ValueError,'stale:timeline'):w.fresh(s,changed)
        for key,value in (('timebase_ticks','8475667200'),('end_ticks','1'),('zero_point_ticks','1')):
            changed=copy.deepcopy(snap);changed[key]=value
            with self.assertRaisesRegex(ValueError,'stale:timeline'):w.fresh(s,changed)

    def test_bind_existing_requires_permission_and_safe_track(self):
        _,s,snap=self.existing_track_fixture()
        with self.assertRaisesRegex(ValueError,'quote required'):w.bind_existing(s,snap,2,'')
        with self.assertRaisesRegex(ValueError,'track-index'):w.bind_existing(s,snap,None,'选V3')
        for track_index,key,value,error in ((2,'clips',[{'id':'occupied'}],'must be empty'),(3,'clips',[{'id':'above'}],'above selected'),(2,'locked',True,'locked/muted'),(2,'muted',True,'locked/muted'),(1,'id','3','identity ambiguous'),(1,'name','V3','ambiguous')):
            changed=copy.deepcopy(snap);changed['tracks'][track_index][key]=value
            state=copy.deepcopy(s);state['baseline']=changed
            with self.assertRaisesRegex(ValueError,error):w.bind_existing(state,changed,2,'选V3')
            self.assertNotIn('track_id',state)
        changed=copy.deepcopy(snap);changed['tracks'][0]['name']='changed'
        with self.assertRaisesRegex(ValueError,'differs'):w.bind_existing(s,changed,2,'选V3')
        w.bind_existing(s,snap,2,'选V3')
        changed=copy.deepcopy(snap);changed['tracks'][3]['clips']=[{'id':'above'}]
        with self.assertRaisesRegex(ValueError,'above selected'):w.target(changed,'V3',s['existing_track_authorization'])
        for key,value in (('id','new-id'),('index',4),('name','renamed'),('locked',True),('muted',True)):
            changed=copy.deepcopy(snap);changed['tracks'][2][key]=value
            with self.assertRaises(ValueError):w.fresh(s,changed)

    def test_stale_srt_timeline_and_invalidated(self):
        changed=copy.deepcopy(self.snap);changed['tracks'][0]['name']='changed'
        with self.assertRaisesRegex(ValueError,'stale:timeline'):w.next_image(self.s,changed)
        self.s['invalidated_reason']='edited'
        with self.assertRaisesRegex(ValueError,'invalidated'):w.next_image(self.s,self.snap)
        del self.s['invalidated_reason'];self.srt.write_text('changed',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'stale:SRT'):w.next_image(self.s,self.snap)

    def test_resume_and_readback_mismatch(self):
        self.generate();w.confirm(self.s,'确认');self.generate();self.saved_backup()
        payload=w.payload(self.s,self.m,self.snap);self.assertEqual(payload['expected_sequence_id'],'seq-A')
        self.assertNotIn('insertClip(',payload['script']);self.assertNotIn('enableQE',payload['script'])
        r=self.s['plan'][0];clip={'id':'clip-1','item_id':'image-1','path':str(self.m.parent/r['file']),'start':r['start_ticks'],'end':r['end_ticks'],'in_point':'0','out_point':str(int(r['end_ticks'])-int(r['start_ticks'])),'disabled':False}
        actual=copy.deepcopy(self.snap);actual['tracks'][1]['clips']=[clip]
        with self.assertRaisesRegex(ValueError,'request_result'):w.readback(self.s,self.m,actual)
        self.s['pending']['request_resolved']=True;w.readback(self.s,self.m,actual)
        self.assertEqual(self.s['plan'][0]['status'],'placed')
        second=w.payload(self.s,self.m,actual);self.assertEqual(self.s['pending']['id'],'002')
        self.assertIn(self.s['plan'][1]['file'].encode('unicode_escape').decode().replace('\\u','\\u'),second['script'])
        bad=copy.deepcopy(actual);bad['tracks'][1]['clips'][0]['end']='1'
        with self.assertRaisesRegex(ValueError,'mismatch'):w.readback(self.s,self.m,bad)
        duplicate=copy.deepcopy(actual);duplicate['tracks'][1]['clips'].append(clip)
        with self.assertRaisesRegex(ValueError,'mismatch'):w.readback(self.s,self.m,duplicate)

    def test_archive_backup_and_visual_gate(self):
        self.generate();w.save(self.m,self.s,'测试中断归档')
        loaded=w.read(self.m);self.assertEqual(loaded['plan'][0]['sha256'],w.filehash(self.png))
        self.assertIn('测试中断归档',self.m.with_name('执行归档.md').read_text(encoding='utf-8'))
        self.saved_backup();self.assertEqual(w.filehash(self.s['backup']['path']),w.filehash(self.project))
        with self.assertRaisesRegex(ValueError,'readback'):w.finish(self.s,{})

    def test_png_truncation_and_crc(self):
        for data in (self.png.read_bytes()[:24], self.png.read_bytes()[:-1],self.png.read_bytes()[:-12]):
            with self.assertRaises(ValueError):w.png_dimensions(data)
        data=bytearray(self.png.read_bytes());data[20]^=1
        with self.assertRaisesRegex(ValueError,'checksum'):w.png_dimensions(bytes(data))

    def test_terminal_image_failure_recovery_and_retry_limit(self):
        fail={'terminal':True,'generated_file_exists':False,'tool_result_id':'failure-1','reason':'tool terminal failure'}
        w.next_image(self.s,self.snap)
        with self.assertRaises(ValueError):w.fail_image(self.s,dict(fail,terminal=False))
        w.fail_image(self.s,fail);self.assertIsNone(self.s['pending'])
        w.next_image(self.s,self.snap);w.fail_image(self.s,fail)
        with self.assertRaisesRegex(ValueError,'two failed'):w.next_image(self.s,self.snap)

    def test_current_state_backup_gate(self):
        with self.assertRaisesRegex(ValueError,'in-memory'):w.backup(self.s,self.m,self.snap)
        self.saved_backup();self.project.write_bytes(b'changed saved state')
        with self.assertRaisesRegex(ValueError,'changed'):w.backup(self.s,self.m,self.snap)

    def test_terminal_save_failure_reconciliation(self):
        w.prepare_save(self.s,self.snap)
        evidence={'terminal':True,'saved':False,'request_id':'save-fail-1','reason':'disk full; space now recovered'}
        with self.assertRaisesRegex(ValueError,'unknown save'):w.fail_save(self.s,self.snap,evidence)
        self.s['pending'].update(request_id='save-fail-1',request_resolved=True)
        with self.assertRaisesRegex(ValueError,'matching request'):w.fail_save(self.s,self.snap,dict(evidence,request_id='wrong'))
        with self.assertRaisesRegex(ValueError,'save not confirmed'):w.record_save(self.s,{'saved':False,'snapshot':self.snap})
        w.fail_save(self.s,self.snap,evidence);self.assertIsNone(self.s['pending']);self.assertNotIn('saved_state',self.s)
        self.assertEqual(len(self.s['failed_saves']),1)
        with self.assertRaisesRegex(ValueError,'in-memory'):w.backup(self.s,self.m,self.snap)
        w.prepare_save(self.s,self.snap);self.assertEqual(self.s['pending']['kind'],'save')

if __name__=='__main__':unittest.main()
