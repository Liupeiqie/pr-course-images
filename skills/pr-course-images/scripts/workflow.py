"""Offline state/gates and auditable Premiere ES3 payloads. Python 3.10+, stdlib only."""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import tempfile
import zlib
from datetime import datetime, timezone

ROOT = Path.home() / 'Pictures' / 'pr-course-images'
TPS = 254016000000
HERE = Path(__file__).resolve().parent

def require(condition, message):
    if not condition:
        raise ValueError(message)

def now():
    return datetime.now(timezone.utc).isoformat()

def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

def filehash(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()

def atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)

def safe_name(value):
    require(value and value not in ('.', '..') and not re.search(r'[<>:"/\\|?*\x00-\x1f]', value), 'invalid Windows filename')
    require(value == value.rstrip('. ') and len(value) <= 100, 'invalid/long filename')
    require(value.split('.')[0].upper() not in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]}, 'reserved filename')
    return value

def save(path, state, event):
    state['updated_at'] = now()
    state.setdefault('history', []).append({'at': now(), 'event': event, 'stage': state['stage']})
    atomic(path, json.dumps(state, ensure_ascii=False, indent=2) + '\n')
    archive(path, state)

def archive(path, s):
    lines = [f"# {s['course']} 配图执行归档", '', f"状态：{s['stage']}", f"更新时间：{s['updated_at']}",
             f"工程：{s['baseline']['project_path']}", f"序列 ID：{s['baseline']['sequence_id']}",
             f"轨道：{s['track_name']}", f"字幕：{s['srt']['path']}", f"字幕 SHA256：{s['srt']['sha256']}",
             f"上限：{s['max_images']}（含样图）", '', '此归档来自状态记录；JSON 回读不能证明画面、字幕可见性或风格。', '',
             '|序号|时间（ticks）|主题|文件|状态|', '|---|---|---|---|---|']
    for row in s.get('plan', []):
        lines.append(f"|{row['id']}|{row['start_ticks']}–{row['end_ticks']}|{row['topic']}|{row.get('file','')}|{row['status']}|")
    lines += ['', '## 事件记录', '']
    lines += [f"- {e['at']}：{e['event']}（{e['stage']}）" for e in s.get('history', [])]
    if s.get('pending'):
        lines += ['', '未决操作：' + json.dumps(s['pending'], ensure_ascii=False)]
    atomic(Path(path).with_name('执行归档.md'), '\n'.join(lines) + '\n')

def parse_srt(path):
    text = Path(path).read_text(encoding='utf-8-sig').replace('\r\n', '\n').strip()
    cues = []
    def ms(h,m,s,f): return ((int(h)*60+int(m))*60+int(s))*1000+int(f)
    for block in re.split(r'\n\s*\n', text):
        lines = block.splitlines()
        idx = 1 if lines and lines[0].strip().isdigit() else 0
        require(len(lines) > idx + 1, 'malformed SRT block')
        m = re.fullmatch(r'(\d+):([0-5]\d):([0-5]\d)[,.](\d{3})\s*-->\s*(\d+):([0-5]\d):([0-5]\d)[,.](\d{3})(?:\s+.*)?', lines[idx])
        require(m is not None, 'malformed SRT timestamp')
        a,b = ms(*m.groups()[:4]), ms(*m.groups()[4:])
        require(0 <= a < b and (not cues or a >= cues[-1]['start_ms']), 'SRT ordering/bounds invalid')
        cues.append({'id':len(cues)+1,'start_ms':a,'end_ms':b,'text':'\n'.join(lines[idx+1:])})
    require(cues, 'empty SRT')
    return cues

def frame_ticks(ms, timebase, ceil=False):
    require(isinstance(ms, int) and not isinstance(ms,bool) and ms >= 0, 'integer milliseconds required')
    n = ms * TPS
    d = 1000 * int(timebase)
    return str(((n+d-1)//d if ceil else n//d)*int(timebase))

def validate_snapshot(s):
    for k in ('project_path','sequence_id','timebase_ticks','zero_point_ticks','end_ticks','width','height','tracks','capabilities'):
        require(k in s, 'snapshot missing '+k)
    require(int(s['timebase_ticks']) > 0 and int(s['end_ticks']) > 0, 'invalid sequence timing')
    require(s['width']>0 and s['height']>0, 'invalid sequence dimensions')
    require(s['capabilities'].get('overwrite') and s['capabilities'].get('import_files'), 'required DOM capability missing')

def original(snap, track_name, track_id=None):
    x = copy.deepcopy(snap)
    x['tracks'] = [t for t in x['tracks'] if not(t['type']=='video' and (t['id']==track_id if track_id is not None else t['name']==track_name))]
    return x

def target(snap, name, existing_authorization=None):
    found = [t for t in snap['tracks'] if t['type']=='video' and t['name']==name]
    require(len(found)==1, 'dedicated track absent or ambiguous')
    t=found[0]
    videos=[x for x in snap['tracks'] if x['type']=='video']
    require(t['id'] and sum(x['id']==t['id'] for x in videos)==1 and sum(x['index']==t['index'] for x in videos)==1, 'dedicated track identity ambiguous')
    if existing_authorization and existing_authorization.get('quote','').strip():
        require(not any(x['clips'] for x in videos if x['index']>t['index']), 'video tracks above selected track must be empty')
    else:
        require(t['index']==max(x['index'] for x in videos), 'dedicated track must be top video track')
    require(t['locked'] is False and not t['muted'], 'dedicated track locked/muted or lock API unavailable')
    return t

def fresh(s, snap):
    require(not s.get('invalidated_reason'), 'plan invalidated; create a reviewed replacement manifest without overwriting history')
    validate_snapshot(snap)
    require(filehash(s['srt']['path'])==s['srt']['sha256'], 'stale:SRT changed; invalidate/replan before continuing')
    require(original(snap,s['track_name'],s.get('track_id'))==s['baseline'], 'stale:timeline changed; invalidate affected plan before continuing')
    t=target(snap,s['track_name'],s.get('existing_track_authorization'))
    require(t['id']==s.get('track_id') and t['index']==s.get('track_index'), 'dedicated track identity changed')
    return t

def init(course, srt, snap, root=ROOT, max_images=15, override_reason='', min_gap_ms=1000, gap_override_quote=''):
    safe_name(course); validate_snapshot(snap)
    require(max_images>0 and (max_images<=15 or override_reason.strip()), '15 image cap needs explicit user override')
    require(min_gap_ms>=0 and (min_gap_ms>=1000 or gap_override_quote.strip()), 'sub-second gap requires explicit user override')
    folder=Path(root)/course; path=folder/'配图清单.json'
    require(not path.exists(), 'existing manifest: resume it; never overwrite')
    name='AI配图_'+course
    require(not any(t['name']==name for t in snap['tracks']), 'pre-existing named track cannot prove new dedicated track; reconcile manually')
    cues=parse_srt(srt)
    s={'schema':1,'course':course,'stage':'blocked:auto_track_creation_unavailable','track_name':name,'baseline':snap,
       'srt':{'path':str(Path(srt).resolve()),'sha256':filehash(srt)},'cues':cues,'max_images':max_images,
       'override_reason':override_reason,'plan':[],'style_confirmed':False,'pending':None}
    s['min_gap_ms']=min_gap_ms;s['gap_override_quote']=gap_override_quote
    save(path,s,'初始化；默认新增指定空顶层视频轨；用户明确指定已有空轨时可 bind-existing')
    return path,s

def bind(s, snap):
    validate_snapshot(snap)
    require(not s.get('track_id'), 'already bound; use check/readback')
    require(original(snap,s['track_name'])==s['baseline'], 'original timeline differs')
    t=target(snap,s['track_name']); require(not t['clips'], 'new track must be empty')
    s['track_id']=t['id']; s['track_index']=t['index']; s['stage']='awaiting_caption_evidence'

def bind_existing(s, snap, track_index, quote):
    validate_snapshot(snap)
    require(quote.strip(), 'explicit user track selection quote required')
    require(isinstance(track_index,int) and not isinstance(track_index,bool) and track_index>=0, '--track-index must be a zero-based video track index')
    require(not s.get('track_id'), 'already bound; use check/readback')
    require(snap==s['baseline'], 'original timeline differs')
    found=[t for t in snap['tracks'] if t['type']=='video' and t['index']==track_index]
    require(len(found)==1, 'selected track absent or ambiguous')
    authorization={'quote':quote,'at':now()}
    t=target(snap,found[0]['name'],authorization)
    require(not t['clips'], 'selected existing track must be empty')
    s.update(track_name=t['name'],track_id=t['id'],track_index=t['index'],
             existing_track_authorization=authorization,baseline=original(snap,t['name'],t['id']),
             stage='awaiting_caption_evidence')

def captions(s, evidence):
    require(s.get('track_id'), 'bound dedicated track required before caption gate')
    require(evidence.get('srt_sha256')==s['srt']['sha256'] and evidence.get('snapshot_sha256')==digest(s['baseline']), 'caption evidence not bound to current sources')
    require(evidence.get('kind') in ('sequence_export','aligned_to_edited_sequence'), 'unmapped source SRT blocked')
    require(evidence.get('independent_captions_visible') is True, 'burned-in-only subtitles blocked; independent captions required')
    require(evidence.get('caption_layer')=='native_captions', 'top video track would cover graphical subtitles; this layout requires native captions or a separately verified placement strategy')
    require(evidence.get('method') and evidence.get('reviewer') and len(evidence.get('anchors',[]))>=3, 'need documented start/middle/end and cut-boundary alignment evidence')
    require(evidence.get('cut_boundaries_checked') is True, 'edited cut boundaries must be checked')
    s['caption_evidence']=evidence; s['stage']='ready_for_plan'

def plan(s, rows):
    require(s.get('caption_evidence') and s.get('track_id'), 'preflight/caption gate not passed')
    require(not any(r['status']!='planned' for r in s['plan']), 'cannot replace active/generated plan; invalidate explicitly')
    require(1<=len(rows)<=s['max_images'], 'image count exceeds cap or empty plan')
    out=[]; previous=0
    for i,row in enumerate(rows):
        a,b,topic_end=row['start_ms'],row['end_ms'],row['topic_end_ms']
        require(0<=a<b<=topic_end, 'image must end by semantic topic change')
        start=frame_ticks(a,s['baseline']['timebase_ticks'],True); end=frame_ticks(b,s['baseline']['timebase_ticks'])
        require(previous<=int(start)<int(end)<=int(s['baseline']['end_ticks']), 'overlap/out-of-bounds/frame collapse')
        if i: require((int(start)-previous)*1000>=s.get('min_gap_ms',1000)*TPS and int(start)>previous, 'leave the configured meaningful gap between images')
        require(row.get('reason') and row.get('prompt') and row.get('cue_ids'), 'semantic rationale/prompt/cue references required')
        cited=[s['cues'][n-1] for n in row['cue_ids'] if isinstance(n,int) and 1<=n<=len(s['cues'])]
        require(len(cited)==len(row['cue_ids']) and any(c['start_ms']<b and c['end_ms']>a for c in cited), 'invalid/non-overlapping cue reference')
        topic=safe_name(row['topic'])
        ms=int(start)*1000//TPS; hh=ms//3600000; mm=ms//60000%60; ss=ms//1000%60
        filename=f'{i+1:03}_{hh:02}-{mm:02}-{ss:02}-{ms%1000:03}_{topic}.png'
        out.append(dict(row,id=f'{i+1:03}',start_ticks=start,end_ticks=end,status='planned',file=filename))
        previous=int(end)
    require(len({r['topic'] for r in out})==len(out), 'repetitive topic names: consolidate semantic moments')
    s['plan']=out; s['stage']='sample_ready'

def next_image(s, snap):
    fresh(s,snap)
    require(not s.get('pending'), 'unresolved operation: reconcile before retry')
    rows=s['plan']; require(rows, 'plan required')
    row=next((r for r in rows if r['status']=='planned'),None)
    require(row is not None, 'no pending images')
    require(row['id']=='001' or s['style_confirmed'], 'sample-only gate: explicit user style confirmation required')
    require(row.get('attempts',0)<2, 'two failed attempts; stop and resolve cause before a reviewed new attempt')
    row['attempts']=row.get('attempts',0)+1
    s['pending']={'kind':'image','id':row['id'],'at':now()}; row['status']='generating'; s['stage']='sample_generating' if row['id']=='001' else 'images_generating'
    return {'id':row['id'],'prompt':row['prompt'],'aspect_ratio':[s['baseline']['width'],s['baseline']['height']],
            'constraints':'简洁庄重叙事插画；禁止文字、数字、标识、水印；底部20%字幕安全区保持简洁；全画幅；不要画字幕。',
            'destination':row['file'],'tool':'image_gen built-in only'}

def png_dimensions(data):
    require(data[:8]==b'\x89PNG\r\n\x1a\n', 'invalid PNG signature')
    pos=8; kinds=[]; compressed=[]; width=height=0
    while pos<len(data):
        require(pos+12<=len(data),'truncated PNG chunk')
        size=struct.unpack('>I',data[pos:pos+4])[0];kind=data[pos+4:pos+8];end=pos+12+size
        require(end<=len(data),'truncated PNG data')
        payload=data[pos+8:pos+8+size]
        require((zlib.crc32(kind+payload)&0xffffffff)==struct.unpack('>I',data[pos+8+size:end])[0],'PNG checksum mismatch')
        kinds.append(kind)
        if kind==b'IHDR':
            require(len(kinds)==1 and size==13,'invalid PNG header')
            width,height=struct.unpack('>II',payload[:8]);require(width>0 and height>0 and width*height<=100000000,'invalid PNG dimensions')
        if kind==b'IDAT':compressed.append(payload)
        if kind==b'IEND':require(size==0 and end==len(data),'invalid PNG end');break
        pos=end
    require(kinds and kinds[0]==b'IHDR' and kinds[-1]==b'IEND' and compressed,'incomplete PNG')
    try:
        dec=zlib.decompressobj();raw=dec.decompress(b''.join(compressed),800000001)
        require(dec.eof and not dec.unused_data and len(raw)>0 and len(raw)<=800000000,'incomplete/oversize PNG pixel data')
    except zlib.error as e:raise ValueError('corrupt PNG pixel data') from e
    return width,height

def register(s, manifest, source, inspection):
    p=s.get('pending'); require(p and p['kind']=='image','no pending image')
    row=next(r for r in s['plan'] if r['id']==p['id'])
    data=Path(source).read_bytes()
    width,height=png_dimensions(data); b=s['baseline']
    require(width*b['height']==height*b['width'],'image must match sequence aspect ratio; regenerate or explicitly crop with image tool')
    require(inspection.get('visually_checked') is True and inspection.get('no_text') is True and inspection.get('caption_safe') is True and inspection.get('notes'),'actual image inspection evidence required')
    dest=Path(manifest).parent/row['file']
    require(not dest.exists() or filehash(dest)==filehash(source),'destination conflict; do not overwrite')
    if not dest.exists(): shutil.copy2(source,dest)
    row.update(status='generated',sha256=filehash(dest),width=width,height=height,inspection=inspection,tool_source=str(source))
    s['pending']=None; s['stage']='awaiting_style_confirmation' if row['id']=='001' and not s['style_confirmed'] else 'images_generating'

def fail_image(s, evidence):
    p=s.get('pending');require(p and p['kind']=='image','no pending image')
    require(evidence.get('terminal') is True and evidence.get('generated_file_exists') is False and evidence.get('tool_result_id') and evidence.get('reason'),'known terminal failure with no generated file required; uncertain result stays pending')
    row=next(r for r in s['plan'] if r['id']==p['id']);row.setdefault('failed_attempts',[]).append(dict(evidence,at=now()));row['status']='planned'
    s['pending']=None;s['stage']='image_failed_retry_available' if row['attempts']<2 else 'blocked:image_retries_exhausted'

def confirm(s, quote):
    require(s['plan'] and s['plan'][0]['status']=='generated','sample must be generated and inspected first')
    require(quote.strip(),'explicit user confirmation quote required')
    s['style_confirmed']=True; s['style_confirmation']={'quote':quote,'at':now(),'sample_sha256':s['plan'][0]['sha256']}; s['stage']='style_confirmed'

def prepare_save(s, snap):
    fresh(s,snap);require(not s.get('pending'),'resolve pending operation before save')
    if s.get('visual_review'):require(match_prefix(s,target(snap,s['track_name'],s.get('existing_track_authorization')))==len(s['plan']),'final save requires all reviewed images')
    code=(HERE/'premiere.jsx').read_text(encoding='utf-8')+'\nvar expected='+json.dumps(snap,ensure_ascii=True)+";\nif(!eq(snapshot(),expected))throw new Error('Stale before save');var result=app.project.save();if(result!==0)throw new Error('Save did not confirm success; inspect disk and request result');return {saved:true,snapshot:snapshot()};"
    s['pending']={'kind':'save','at':now(),'request_id':None};s['stage']='save_prepared'
    return {'expected_project_path':s['baseline']['project_path'],'expected_sequence_id':s['baseline']['sequence_id'],'script':code}

def record_save(s, receipt):
    p=s.get('pending');require(p and p['kind']=='save' and p.get('request_resolved') is True,'save request must have final result')
    require(receipt.get('saved') is True,'save not confirmed');fresh(s,receipt['snapshot'])
    if s.get('visual_review'):require(match_prefix(s,target(receipt['snapshot'],s['track_name'],s.get('existing_track_authorization')))==len(s['plan']),'final saved result differs')
    s['saved_state']={'snapshot_sha256':digest(receipt['snapshot']),'project_sha256':filehash(s['baseline']['project_path']),'at':now()}
    s['pending']=None;s['stage']='completed' if s.get('visual_review') else 'current_state_saved'

def fail_save(s, snap, evidence):
    p=s.get('pending');require(p and p['kind']=='save' and p.get('request_resolved') is True,'unknown save cannot be cleared; resolve request first')
    require(evidence.get('terminal') is True and evidence.get('saved') is False and evidence.get('request_id')==p.get('request_id') and evidence.get('reason'),'terminal save failure evidence and matching request ID required')
    fresh(s,snap)
    s.setdefault('failed_saves',[]).append(dict(evidence,at=now(),snapshot_sha256=digest(snap)))
    s.pop('saved_state',None);s.pop('backup',None)
    s['pending']=None;s['stage']='interrupted:save_failed'

def backup(s, manifest, snap):
    fresh(s,snap)
    require(s.get('saved_state',{}).get('snapshot_sha256')==digest(snap),'current in-memory state must be saved and verified before backup')
    source=Path(s['baseline']['project_path']); require(source.is_file(),'saved project unavailable')
    require(s['saved_state']['project_sha256']==filehash(source),'saved project changed; verify save again')
    sha=filehash(source); folder=Path(manifest).parent/'工程备份'; folder.mkdir(exist_ok=True)
    dest=folder/(source.stem+'_'+sha[:12]+source.suffix)
    if not dest.exists(): shutil.copy2(source,dest)
    require(filehash(dest)==sha,'backup verification failed')
    s['backup']={'path':str(dest),'sha256':sha,'source_sha256':sha,'at':now()}

def match_prefix(s, t):
    clips=t['clips']; rows=s['plan']
    require(len(clips)<=len(rows),'unexpected target clips')
    for i,c in enumerate(clips):
        r=rows[i]
        require(c['path'].replace('\\','/').lower()==str(Path(s['_manifest']).parent/r['file']).replace('\\','/').lower() and c['start']==r['start_ticks'] and c['end']==r['end_ticks'] and not c['disabled'], 'readback mismatch: foreign/duplicate/misaligned target clip')
    return len(clips)

def payload(s, manifest, snap):
    t=fresh(s,snap); s['_manifest']=str(Path(manifest).resolve())
    require(s['style_confirmed'],'style confirmation required')
    require(not s.get('pending'),'unknown/pending request must be resolved first')
    require(s.get('backup') and filehash(s['backup']['path'])==s['backup']['sha256'],'verified saved-project backup required')
    require(filehash(s['baseline']['project_path'])==s['backup']['source_sha256'],'saved project changed after backup; back up again')
    n=match_prefix(s,t)
    require(n<len(s['plan']),'all target clips already present; run readback')
    r=s['plan'][n]; require(r['status'] in ('generated','placed'),'image not generated')
    image_path=Path(manifest).resolve().parent/r['file']
    require(image_path.is_file() and filehash(image_path)==r['sha256'],'image missing/changed')
    # Append in chronological order so default still duration can never overwrite a later clip.
    cfg={'before':snap,'track_index':s['track_index'],'path':str(image_path),'start':r['start_ticks'],'end':r['end_ticks']}
    code=(HERE/'premiere.jsx').read_text(encoding='utf-8')+'\nvar C='+json.dumps(cfg,ensure_ascii=True)+';\n'+WRITE
    s['pending']={'kind':'premiere','id':r['id'],'at':now(),'request_id':None}; s['stage']='write_prepared'
    return {'expected_project_path':s['baseline']['project_path'],'expected_sequence_id':s['baseline']['sequence_id'],'script':code}

WRITE = r'''
if(!eq(snapshot(),C.before))throw new Error('Stale timeline; no write performed.');
var s=app.project.activeSequence,t=s.videoTracks[C.track_index],pi=null,matches=[];
function find(bin){var i,x;if(!bin.children)return;for(i=0;i<bin.children.numItems;i++){x=bin.children[i];try{if(norm(x.getMediaPath())===norm(C.path))matches.push(x);}catch(ignore){}find(x);}}
find(app.project.rootItem);
if(matches.length>1)throw new Error('Duplicate project items; reconcile first.');
if(matches.length===0){app.project.importFiles([C.path],true,app.project.rootItem,false);find(app.project.rootItem);}
if(matches.length!==1)throw new Error('Import did not yield exactly one image.');
pi=matches[0]; pi.setScaleToFrameSize();
var count=t.clips.numItems;
// Adobe's documented track API accepts seconds; Time is constructed from exact ticks.
t.overwriteClip(pi,tm(C.start).seconds);
if(t.clips.numItems!==count+1)throw new Error('Unexpected overwrite outcome; read back before retry.');
var c=t.clips[count];
if(norm(c.projectItem.getMediaPath())!==norm(C.path)||String(c.start.ticks)!==C.start)throw new Error('Placement mismatch; read back.');
c.end=tm(C.end);
if(String(c.end.ticks)!==C.end)throw new Error('Trim mismatch; read back.');
return snapshot();
'''

def readback(s, manifest, snap):
    t=fresh(s,snap); s['_manifest']=str(Path(manifest).resolve()); n=match_prefix(s,t)
    for i,r in enumerate(s['plan']):
        if i<n:
            require(Path(manifest).parent.joinpath(r['file']).is_file() and filehash(Path(manifest).parent/r['file'])==r.get('sha256'),'registered image changed')
            r['status']='placed'; r['clip_id']=t['clips'][i]['id']
    p=s.get('pending')
    if p and p['kind']=='premiere':
        require(p.get('request_resolved') is True,'query request_result and record final status before clearing pending write')
        s['pending']=None
    s['stage']='awaiting_visual_review' if n==len(s['plan']) else 'ready_for_next_write'
    return {'placed':n,'total':len(s['plan'])}

def finish(s,evidence):
    require(s['stage']=='awaiting_visual_review' and not s.get('pending'),'all writes need readback first')
    require(evidence.get('original_audio_intact') is True and evidence.get('independent_captions_visible') is True and evidence.get('fullscreen_images') is True and evidence.get('gaps_and_topic_ends') is True and evidence.get('notes'),'actual Program Monitor/playback review required')
    require(set(evidence.get('image_ids',[]))=={r['id'] for r in s['plan']},'review every image start/end')
    s['visual_review']=evidence;s['stage']='awaiting_final_save'

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['snapshot-script','init','bind-track','bind-existing','captions','plan','next-image','register','fail-image','confirm-style','prepare-save','record-save','fail-save','backup','prepare-write','request','readback','finish','interrupt','invalidate','status','archive'])
    p.add_argument('--manifest');p.add_argument('--snapshot');p.add_argument('--input');p.add_argument('--output');p.add_argument('--course');p.add_argument('--srt');p.add_argument('--root',default=str(ROOT));p.add_argument('--max-images',type=int,default=15);p.add_argument('--quote',default='');p.add_argument('--source');p.add_argument('--request-id');p.add_argument('--resolved',action='store_true');p.add_argument('--reason',default='')
    p.add_argument('--min-gap-ms',type=int,default=1000);p.add_argument('--gap-override-quote',default='')
    p.add_argument('--track-index',type=int)
    a=p.parse_args(); result=None
    if a.command=='snapshot-script':
        result={'script':(HERE/'premiere.jsx').read_text(encoding='utf-8')+'\nreturn snapshot();'}
    elif a.command=='init':
        path,s=init(a.course,a.srt,read(a.snapshot),Path(a.root),a.max_images,a.quote,a.min_gap_ms,a.gap_override_quote);result={'manifest':str(path),'stage':s['stage'],'snapshot_sha256':digest(s['baseline'])}
    else:
        require(a.manifest,'--manifest required');s=read(a.manifest);command=a.command
        if command=='bind-track':bind(s,read(a.snapshot))
        elif command=='bind-existing':
            bind_existing(s,read(a.snapshot),a.track_index,a.quote)
            result={'stage':s['stage'],'track_name':s['track_name'],'track_id':s['track_id'],'track_index':s['track_index'],'snapshot_sha256':digest(s['baseline'])}
        elif command=='captions':captions(s,read(a.input))
        elif command=='plan':plan(s,read(a.input))
        elif command=='next-image':result=next_image(s,read(a.snapshot))
        elif command=='register':register(s,a.manifest,a.source,read(a.input))
        elif command=='fail-image':fail_image(s,read(a.input))
        elif command=='confirm-style':confirm(s,a.quote)
        elif command=='prepare-save':result=prepare_save(s,read(a.snapshot))
        elif command=='record-save':record_save(s,read(a.input))
        elif command=='fail-save':fail_save(s,read(a.snapshot),read(a.input))
        elif command=='backup':backup(s,a.manifest,read(a.snapshot))
        elif command=='prepare-write':result=payload(s,a.manifest,read(a.snapshot))
        elif command=='request':
            require(s.get('pending') and s['pending']['kind'] in ('premiere','save'),'no pending PR write/save');require(a.request_id,'request ID required')
            s['pending']['request_id']=a.request_id;s['pending']['request_resolved']=a.resolved;s['stage']='write_result_recorded' if a.resolved else 'interrupted:unknown_write'
        elif command=='readback':result=readback(s,a.manifest,read(a.snapshot))
        elif command=='finish':finish(s,read(a.input))
        elif command=='interrupt':s['stage']='interrupted';require(a.reason,'interruption reason required')
        elif command=='invalidate':s['stage']='blocked:stale_inputs';s['invalidated_reason']=a.reason;require(a.reason,'invalidation reason required')
        elif command in ('status','archive'):
            archive(a.manifest,s);result={'stage':s['stage'],'snapshot_sha256':digest(s['baseline']),'pending':s.get('pending'),'images':[{k:r.get(k) for k in ('id','status','file')} for r in s['plan']]}
        if command not in ('status','archive'):save(a.manifest,s,command+('：'+a.reason if a.reason else ''))
        if result is None:result={'stage':s['stage']}
    output=json.dumps(result,ensure_ascii=False,indent=2)+'\n'
    if a.output:atomic(a.output,output)
    else:print(output)

if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,TypeError,OSError) as e:
        print(json.dumps({'error':str(e)},ensure_ascii=False),file=sys.stderr);sys.exit(2)
