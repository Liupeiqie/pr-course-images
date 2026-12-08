// ES3 function-body prelude. Read only until WRITE_ACTION is appended.
function norm(p) { return String(p).replace(/\\/g, '/').toLowerCase(); }
function tm(v) { var t = new Time(); t.ticks = String(v); return t; }
function eq(a,b) {
    if (typeof a !== typeof b) return false;
    if (a === null || b === null || typeof a !== 'object') return a === b;
    var k, n=0, m=0; for(k in a) if(a.hasOwnProperty(k)){n++;if(!b.hasOwnProperty(k)||!eq(a[k],b[k]))return false;}
    for(k in b)if(b.hasOwnProperty(k))m++; return n===m;
}
function clipData(c) {
    var path=''; try {path=c.projectItem.getMediaPath();}catch(ignore){}
    return {id:String(c.nodeId),item_id:c.projectItem?String(c.projectItem.nodeId):'',path:path,
        start:String(c.start.ticks),end:String(c.end.ticks),in_point:String(c.inPoint.ticks),out_point:String(c.outPoint.ticks),disabled:!!c.disabled};
}
function snapshot() {
    var p=app.project,s=p.activeSequence,gs=[s.videoTracks,s.audioTracks],types=['video','audio'],tracks=[],g,i,j,t,cs;
    for(g=0;g<2;g++)for(i=0;i<gs[g].numTracks;i++){
        t=gs[g][i];cs=[];for(j=0;j<t.clips.numItems;j++)cs.push(clipData(t.clips[j]));
        tracks.push({type:types[g],index:i,id:String(t.id),name:t.name,muted:!!t.isMuted(),locked:typeof t.isLocked==='function'?!!t.isLocked():null,clips:cs});
    }
    return {project_path:p.path,sequence_id:String(s.sequenceID),timebase_ticks:String(s.timebase),zero_point_ticks:String(s.zeroPoint),
        end_ticks:String(s.end),width:s.frameSizeHorizontal,height:s.frameSizeVertical,tracks:tracks,
        capabilities:{overwrite:typeof s.videoTracks[0].overwriteClip==='function',import_files:typeof p.importFiles==='function',
        auto_track_creation:false},caption_tracks_included:false};
}
