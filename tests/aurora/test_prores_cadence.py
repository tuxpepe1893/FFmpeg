import copy
import hashlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prores_cadence import COUNT, MOV_HZ, NS, RATES, SCALE_NS, TAGS_CADENCE, mov_step, nearest, plans, validate


def path(rate,count,scale,track,ceil_ns=False):
    """Model monotonic keyframes, one frame per block and no edit/start offset."""
    n,d=rate
    cluster=None
    clusters=0
    history=[]
    duration=(NS*d//n)//scale
    for i in range(count):
        pts=(i*NS*d+(n-1 if ceil_ns else 0))//n
        if cluster is None or pts-cluster >= min(500000000,32767*scale,65535000000):
            cluster=pts//scale*scale
            clusters+=1
        relative=nearest(pts-cluster,scale)
        assert 0<=relative<=32767
        block=cluster//scale+relative
        assert block==nearest(pts,scale)
        history.append((block,duration,nearest(block*scale*track,NS),nearest(duration*scale*track,NS)))
    return history,clusters


def arithmetic():
    print('Model only. 241 frames per rate, floor and ceiling nanosecond inputs.')
    print('fps | old 30000 Hz ticks/frame | new 120000 Hz ticks/frame | old/new clusters | max MKV error ns')
    for n,d in RATES+((50,1),(60,1),(48,1),(120000,1001),(120,1)):
        step=mov_step((n,d))
        _,old_clusters=path((n,d),241,1000000,30000)
        worst=0
        for ceil_ns in (False,True):
            h,new_clusters=path((n,d),241,SCALE_NS,MOV_HZ,ceil_ns)
            assert len(h)==241
            for i,(block,dur,pts,length) in enumerate(h):
                assert (pts,length)==(i*step,step)
                assert dur>0 and nearest(block*SCALE_NS*MOV_HZ,NS)==pts
                error=abs(block*SCALE_NS*n-NS*d*i)
                assert 2*error<=n*(SCALE_NS+2)
                worst=max(worst,(error+n-1)//n)
        print(f'{n}/{d} | {30000*d}/{n} | {step} | {old_clusters}/{new_clusters} | {worst}')
    # The 120 kHz track deliberately excludes 47.952 fps.
    try:
        mov_step((48000,1001))
    except ValueError:
        pass
    else:
        raise AssertionError('unrepresentable cadence')
    # Isolate each required setting. More MOV ticks alone cannot undo a coarse MKV.
    coarse,_=path((30,1),COUNT,1000000,MOV_HZ)
    assert coarse[1][2]!=4000 and coarse[-1][3]!=4000
    for rate in ((24000,1001),(60000,1001)):
        n,d=rate
        assert (30000*d)%n!=0
        old,_=path(rate,COUNT,SCALE_NS,30000)
        assert any(x[2]*n!=i*30000*d for i,x in enumerate(old))
    # A scale can be adequate for PTS yet truncate the last duration.
    middle,_=path((30,1),COUNT,8000,MOV_HZ)
    assert all(a[2]==4000*i for i,a in enumerate(middle)) and middle[-1][3]!=4000


def synthetic(profile, labels):
    rate=RATES[profile]
    grid,_=path(rate,COUNT,SCALE_NS,MOV_HZ)
    docs={}
    for key in ('sample.mov','remux.mkv','copy.mov'):
        mkv=key=='remux.mkv'
        hz=NS//SCALE_NS if mkv else MOV_HZ
        packets=[]
        for i,(pts_mkv,dur_mkv,pts_mov,dur_mov) in enumerate(grid):
            p,d=(pts_mkv,dur_mkv) if mkv else (pts_mov,dur_mov)
            # Sizes and digests act only as unique synthetic identity labels here.
            packets.append(dict(pts=p,dts=p,duration=d,size=labels[i]['size'],data_hash=labels[i]['data_hash']))
        docs[key]=dict(streams=[dict(codec_name='prores',codec_tag_string=TAGS_CADENCE[profile],
                                     time_base=f'1/{hz}')], packets=packets)
    return docs


def acceptance(receipts):
    rejected=0
    for index in range(len(RATES)):
        argv=plans(index)
        assert len(argv)==6 and [a[0] for a in argv]==['ffmpeg','ffprobe','gst-launch-1.0','ffprobe','ffmpeg','ffprobe']
        assert 'timecodescale=4000' in argv[2]
        assert all(a[a.index('-video_track_timescale')+1]=='120000' for a in (argv[0],argv[4]))
        assert all('v4l2' not in w and '/dev' not in w for a in argv for w in a)
        labels=receipts[index]['files']['sample.mov']['packets']
        docs=synthetic(index,labels)
        validate(index,docs)
        for file in docs:
            for row in range(COUNT):
                for k in ('pts','dts','duration','size','data_hash'):
                    bad=copy.deepcopy(docs)
                    pkt=bad[file]['packets'][row]
                    if k=='size':
                        pkt[k]=str(int(pkt[k])+1)
                    elif k=='data_hash':
                        pkt[k]='SHA256:'+'0'*64
                    else:
                        pkt[k]+=1
                        if k=='pts':
                            pkt['dts']+=1
                    try:
                        validate(index,bad)
                    except ValueError:
                        rejected+=1
                    else:
                        raise AssertionError((index,file,row,k))
            for k in ('time_base','codec_name','codec_tag_string'):
                bad=copy.deepcopy(docs)
                bad[file]['streams'][0][k]='unexpected'
                try:
                    validate(index,bad)
                except ValueError:
                    rejected+=1
                else:
                    raise AssertionError((index,file,k))
    assert rejected==594
    print('Synthetic 3-file controls accepted:',len(RATES),'mutations rejected:',rejected)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('require assertions')
    labels = [dict(size=str(i+1), data_hash='SHA256:'+hashlib.sha256(bytes([i])).hexdigest())
              for i in range(COUNT)]
    arithmetic()
    acceptance([{'files': {'sample.mov': {'packets': labels}}} for _ in RATES])
