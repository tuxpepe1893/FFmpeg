"""ProRes cadence QA. Pure arithmetic, data validation and argument generation."""
import re

RATES = ((24000,1001), (24,1), (25,1), (30000,1001), (60000,1001), (30,1))
TAGS_CADENCE = ('apco','apcs','apcn','apch','ap4h','ap4x')
SCALE_NS = 4000
MOV_HZ = 120000
COUNT = 6
NS = 1000000000


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def nearest(a, b):
    check(a >= 0 and b > 0, 'only nonnegative times')
    return (a + b//2)//b


def mov_step(rate):
    n, d = rate
    step, rest = divmod(MOV_HZ*d, n)
    check(step > 0 and rest == 0, 'unsupported movie time base')
    return step


def plans(profile):
    """Only test patterns and fixed temporary names in the existing isolated test."""
    check(type(profile) is int and 0 <= profile < len(RATES), 'profile')
    n,d=RATES[profile]
    pixel='yuv422p10le' if profile < 4 else 'yuva444p10le'
    def probe(name):
        entries='stream=codec_name,codec_tag_string,time_base:packet=pts,dts,duration,size,data_hash'
        return ('ffprobe','-v','error','-select_streams','v:0','-show_entries',entries,
                '-show_data_hash','sha256','-of','json',name)
    track=('-video_track_timescale',str(MOV_HZ),'-movie_timescale',str(MOV_HZ))
    return (
        ('ffmpeg','-nostdin','-y','-v','error','-filter_threads','1',
         '-f','lavfi','-i',f'testsrc2=size=192x128:rate={n}/{d}','-frames:v',str(COUNT),
         '-pix_fmt',pixel,'-c:v','prores_ks','-profile:v',str(profile),'-threads:v','1',
         *track,'sample.mov'),
        probe('sample.mov'),
        ('gst-launch-1.0','-q','filesrc','location=sample.mov','!','qtdemux',
         '!','matroskamux',f'timecodescale={SCALE_NS}','!','filesink','location=remux.mkv'),
        probe('remux.mkv'),
        ('ffmpeg','-nostdin','-y','-v','error','-threads:v','1','-i','remux.mkv',
         '-map','0:v:0','-c:v','copy',*track,'copy.mov'),
        probe('copy.mov'),
    )


def validate(profile, probes):
    """Check integer timestamps, independent duration and payload for each packet."""
    check(set(probes)=={'sample.mov','remux.mkv','copy.mov'}, 'files')
    n,d = RATES[profile]
    expected = mov_step((n,d))
    identities = []
    for name in ('sample.mov','remux.mkv','copy.mov'):
        doc = probes[name]
        mkv = name == 'remux.mkv'
        hz = NS // SCALE_NS if mkv else MOV_HZ
        check(len(doc['streams']) == 1, 'stream count')
        stream = doc['streams'][0]
        check(stream['codec_name']=='prores' and stream['codec_tag_string']==TAGS_CADENCE[profile],
              'profile')
        check(stream['time_base']==f'1/{hz}', 'time base')
        check(len(doc['packets'])==COUNT, 'packet count')
        ident=[]
        for i,p in enumerate(doc['packets']):
            check(all(type(p[k]) is int for k in ('pts','dts','duration')), 'integer fields')
            check(p['pts']==p['dts'] and p['duration']>0, 'DTS and duration')
            if mkv:
                # At most half a Matroska tick for PTS and one truncated tick for duration.
                check(2*abs(p['pts']*n - i*d*hz) <= n, 'MKV PTS')
                check(p['duration']==(NS*d//n)//SCALE_NS, 'MKV duration')
            else:
                check(p['pts']==i*expected, 'MOV PTS')
                check(p['duration']==expected, 'MOV duration')
            check(re.fullmatch('[1-9][0-9]*',p['size']) and
                  re.fullmatch('SHA256:[0-9a-f]{64}',p['data_hash']), 'identity fields')
            ident.append((p['size'],p['data_hash']))
        check(len({v[1] for v in ident})==COUNT,'distinct test frames')
        identities.append(ident)
    check(identities[0]==identities[1]==identities[2], 'ordered payloads')
