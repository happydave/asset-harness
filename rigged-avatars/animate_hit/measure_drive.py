"""WI 2901: fists forward of the guard, largest fist step and head recoil, per drive.  measure_drive.py REPORT.json"""
import json,sys
r=json.load(open(sys.argv[1]))
def m(fr):
    g=fr[8]; o={}
    for h in ('hand_l','hand_r'):
        o[h+' fwd of guard max cm']=round(max((g[h][1]-x[h][1])*100 for x in fr),1)
        st=[(sum((a-b)**2 for a,b in zip(fr[i][h],fr[i-1][h]))**.5*100,i) for i in range(1,len(fr))]
        o[h+' max step cm']=[round(max(st)[0],1),max(st)[1]]
    b=[(x['Head'][1]-g['Head'][1])*100 for x in fr]; o['head back peak cm']=[round(max(b),1),b.index(max(b))]
    return o
print('drive',m(r['frames'])); print(r['against']['name'],m(r['against']['frames'])); print('over',[(x['f'],x['over']) for x in r['frames'] if x['over']])
