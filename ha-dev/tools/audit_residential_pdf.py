"""Sample PDF A5.4 independently and align a captured orthographic camera.

The inputs are the official PDF, original PNG, and browser capture. This script
never imports the production tracing or reads the v1 fixture.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import pymupdf

# A separate read of sheet A5.4, rasterized at 5400x3600 and cropped at 120,120.
# Some walls use the centre of a picked face pair read by the raster probe below.
# sample tuple: id, axis, first and second pixel span, visible face pair.
WALLS = [
    ('north','x',345,527,(87,112)), ('west','z',745,1075,(110,135)),
    ('south','x',488,684,(1212,1237)), ('east','z',710,965,(1611,1636)),
    ('bed3-west','z',839,1120,(589,604)), ('bed2-west','z',864,1108,(912,926)),
    ('master-west','z',775,947,(1233,1247)), ('bath1-south','x',620,687,(361,376)),
    ('bath2-south','x',1280,1338,(361,376)), ('master-closet-return','x',1554,1589,(585,599)),
    ('balcony-head','x',1260,1281,(1030,1044)), ('bed2-closet-back','x',1112,1189,(539,553)),
    ('bath1-east','z',150,220,(922,936)), ('bath2-west','z',165,240,(1247,1260)),
    ('utility-south','x',621,683,(469,483)), ('bed3-closet-return','z',681,711,(787,801)),
]
# Native pixels selected on opposed reveals and on the open-leaf line.
FEATURES = [
    ('D1',((157,100),(269,100)),((156,112),(157,224))),
    ('D2-bed3',((619,640),(730,640)),((621,647),(621,760))),
    ('D2-bed2',((936,640),(1049,640)),((939,648),(939,759))),
    ('D2-master',((1240,385),(1240,498)),((1248,387),(1359,387))),
    ('D2-bath1',((801,369),(913,369)),((911,361),(911,249))),
    ('D2-bath2',((1364,369),(1476,369)),((1366,361),(1366,250))),
    ('D2-store',((945,369),(1059,369)),((948,361),(948,249))),
    ('D3',((704,385),(704,450)),((711,386),(753,428))),
    ('D4-bed3',((803,735),(912,735)),None),
    ('D4-bed2',((1101,641),(1232,641)),None),
    ('D4-master',((1540,385),(1540,585)),None),
    ('D6',((1295,1037),(1563,1037)),None),
    ('W1',((249,1224),(476,1224)),None),
    ('W2-3',((702,1224),(814,1224)),None),
    ('W2-2',((1028,1224),(1141,1224)),None),
]
# Symbol centres taken from the original drawing, doors and callout symbols ignored.
FIXTURES = [
    ('kitchen-run',(459,151)), ('kitchen-peninsula',(385,409)), ('kitchen-fridge',(539,399)),
    ('master-bed',(1373,823)), ('master-wardrobe',(1581,481)),
    ('bed3-wardrobe',(858,690)), ('bed2-wardrobe',(1167,583)),
    ('bath1-fixtures',(649,268)), ('bath2-fixtures',(1307,269)),
    ('bath1-toilet',(754,159)), ('bath2-toilet',(1427,160)),
    ('bath1-vanity',(866,150)), ('bath2-vanity',(1554,150)),
]


def png(crop):
    return Image.fromarray(crop.astype('uint8'))


def sample_pdf(source):
    with pymupdf.open(source/'source-original.pdf') as document:
        page = document[0]
        words = page.get_text().splitlines()
        assert 'A5.4' in words and '1 THREE BEDROOM TYPE A - UNIT' in words
        result = page.get_pixmap(matrix=pymupdf.Matrix(5400/2592,5400/2592),colorspace=pymupdf.csGRAY)
        pixels = np.frombuffer(result.samples,dtype=np.uint8).reshape(result.height,result.width)
        crop = pixels[120:1750,120:1800].copy()
    original = np.asarray(Image.open(source/'floorplan-type-a-original.png').convert('L'))
    similarity = float(np.corrcoef(crop.flatten(),original.flatten())[0,1])
    assert similarity>.90, f'PDF and supplied crop registration mismatch: {similarity:.3f}'
    return crop, similarity


def screen_to_world(pixel):
    # Trace calibration independently read from the dimension ticks and finished-face intersection.
    x,y = pixel
    return ((x-135.0)*12.192/1501.5-6.096, (1212.0-y)*9.144/1125.5-4.572)


def world_to_screen(world):
    x,z = world
    return (135.0+(x+6.096)*1501.5/12.192, 1212.0-(z+4.572)*1125.5/9.144)


def xz(vertex):
    return (vertex[0],vertex[2])


def offset(origin,point):
    return tuple(b-a for a,b in zip(origin,point))


def round_point(p):
    return [round(x,5) for x in p]


def sample_face(pixels,axis,span,near):
    source = pixels if axis=='x' else pixels.T
    radius = 4
    samples = source[near-radius:near+radius+1,span[0]:span[1]]
    rows = (samples<165).sum(axis=1)
    peak = rows.max()
    assert peak >= len(samples[0])*.3, (axis,span,near,peak)
    credible = rows >= peak*.86
    return float(np.average(np.arange(near-radius,near+radius+1)[credible],weights=rows[credible]))


def main(source, output):
    crop, similarity = sample_pdf(source)
    measured = json.loads((output/'browser-runtime.json').read_text(encoding='utf8'))
    snap = measured['snapshot']
    checks = []
    dots = []
    def point_check(kind, identity, pixel, actual, tolerance, basis='A5.4 detail 1 PDF raster'):
        expected = screen_to_world(pixel)
        delta = math.dist(expected,actual)
        checks.append(dict(category=kind,feature=identity,source_basis=basis,source_native_xy=round_point(pixel),
                           expected=round_point(expected),measured=round_point(actual),delta_m=round(delta,5),
                           tolerance_m=tolerance,within_tolerance=delta<=tolerance))
        dots.append((pixel,world_to_screen(actual),delta<=tolerance))
    def length_check(kind, identity, first, second, tolerance):
        delta = abs(first-second)
        checks.append(dict(category=kind,feature=identity,source_basis='A5.4 detail 1 PDF raster',source_native_xy=None,
                           expected=round(first,5),measured=round(second,5),delta_m=round(delta,5),
                           tolerance_m=tolerance,within_tolerance=delta<=tolerance))
    for ident,axis,start,end,faces in WALLS:
        f1,f2 = [sample_face(crop,axis,(start,end),n) for n in faces]
        mid = (f1+f2)/2
        ar,br = (0,1) if axis=='x' else (1,0)
        pieces = [piece for piece in snap['wallPieces'] if piece['id']==ident and piece['kind']=='pier']
        runtime_points = [xz(point) for p in pieces for point in p['line']]
        actual_normal = sum(pt[br] for pt in runtime_points)/len(runtime_points)
        for label,value in [('a',start+7),('b',end-7)]:
            px = (value,mid) if axis=='x' else (mid,value)
            along = screen_to_world(px)[ar]
            on_span = any(min(xz(line)[ar] for line in piece['line']) <= along <= max(xz(line)[ar] for line in piece['line']) for piece in pieces)
            assert on_span,(ident,px)
            actual = (along,actual_normal) if axis=='x' else (actual_normal,along)
            point_check('wall centreline',f'{ident}/{label}',px,actual,.036)
        a,b = ((start,f1),(start,f2)) if axis=='x' else ((f1,start),(f2,start))
        length_check('wall thickness',ident,math.dist(screen_to_world(a),screen_to_world(b)),pieces[0]['thickness'],.036)
    all_features = {item['id']:item for item in snap['doors']+snap['windows']}
    for identity,ends,leaf in FEATURES:
        item = all_features[identity]
        actual = sorted([xz(p) for p in item['ends']])
        expected = sorted([*ends],key=screen_to_world)
        for i,(source_point,actual_point) in enumerate(zip(expected,actual)):
            point_check('jamb',f'{identity}/{i+1}',source_point,actual_point,.045)
        length_check('opening width',identity,math.dist(*map(screen_to_world,ends)),math.dist(*actual),.040)
        if leaf:
            for i,(source_point,actual_point) in enumerate(zip(leaf,map(xz,item['leaf']))):
                point_check('door leaf',f'{identity}/{i+1}',source_point,actual_point,.050)
    for kind,points,actual in [
        ('balcony slab',[(1247,1044),(1610,1044),(1610,1231),(1247,1231)],snap['balcony']),
        ('conditioned outline',[(110,87),(1636,87),(1636,1037),(1247,1037),(1247,1237),(110,1237)],snap['shell']),
        ('bed3 jog',[(788,648),(788,740),(912,740)],snap['rooms']['room:bed3']),
        ('master closet recess',[(1533,384),(1533,599),(1611,599)],snap['rooms']['room:master']),
    ]:
        for i,p in enumerate(points):
            read = min(actual,key=lambda w:math.dist(screen_to_world(p),w))
            point_check(kind,str(i+1),p,read,.045)
    furniture = {d['id']:d for d in snap['furniture']}
    for key,point in FIXTURES:
        asset = furniture[f'furniture:{key}']
        point_check('plan furniture placement origin',key,point,xz(asset['meshOrigin']),.070)
    for identity,width,depth in [('master-bed',1.524,2.032)]:
        asset = furniture[f'furniture:{identity}']
        dims = [abs(x-y) for x,y in zip(*asset['aabb'])]
        length_check('labelled bed width',identity,width,dims[2],.095)
        length_check('labelled bed length',identity,depth,dims[0],.12)
    (output/'pdf-crop-registered.png').write_bytes(_image_bytes(png(crop)))
    report = dict(sheet='A5.4',detail=1,pdf_page=1,raster_size=[5400,3600],crop_box=[120,120,1800,1750],
                  supplied_crop_correlation=round(similarity,6),
                  source_hashes={n:hashlib.sha256((source/n).read_bytes()).hexdigest() for n in ('source-original.pdf','floorplan-type-a-original.png')},
                  independent_inputs='PDF raster face sampling and separately picked native-pixel points. Measured world locations come from live Three.js mesh transforms and vertices.',
                  build=snap['build'],checks=checks)
    report['summary'] = {'count':len(checks),'within_tolerance':sum(r['within_tolerance'] for r in checks),'max_delta_m':max(r['delta_m'] for r in checks)}
    (output/'coordinate-comparison.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    with (output/'coordinate-comparison.csv').open('w',encoding='utf-8-sig',newline='') as file:
        writer = csv.DictWriter(file,fieldnames=list(checks[0]))
        writer.writeheader()
        writer.writerows(checks)
    overlay = register_render(crop,output,measured['ortho']['registration'],dots)
    overlay.save(output/'same-scale-overlay.png')
    print(report['summary'])
    for row in checks:
        if not row['within_tolerance']:
            print(row)
    return len(checks) == report['summary']['within_tolerance']


def _image_bytes(image):
    from io import BytesIO
    stream = BytesIO()
    image.save(stream,format='PNG')
    return stream.getvalue()


def register_render(crop,output,registration,dots):
    width,height = 1680,1630
    camera = Image.open(output/'orthographic-three.png').convert('RGB')
    ox,oy = registration[0]
    ax,ay = offset(registration[0],registration[1]); bx,by = offset(registration[0],registration[2]);
    assert ax>0 and by>0 and abs(ay)+abs(bx)<.001
    x0,z0 = screen_to_world((0,0))
    dx = screen_to_world((1,0))[0]-x0
    dz = screen_to_world((0,1))[1]-z0
    affine = (ax*dx,bx*dz,ox+ax*x0+bx*z0,ay*dx,by*dz,oy+ay*x0+by*z0)
    match = camera.transform((width,height),Image.Transform.AFFINE,affine,Image.Resampling.BICUBIC,
                             fillcolor=camera.getpixel((0,0))).convert('RGB')
    values = np.asarray(match,dtype=np.int16)
    distance = abs(values-np.asarray(camera.getpixel((0,0)),dtype=np.int16)).max(axis=2)
    alpha = np.where(distance>5,107,0).astype(np.uint8)
    source = png(crop).convert('RGBA')
    match_rgba = match.convert('RGBA')
    match_rgba.putalpha(png(alpha))
    combined = Image.alpha_composite(source,match_rgba).convert('RGB')
    draw = ImageDraw.Draw(combined)
    for p,actual,ok in dots:
        draw.line((p,actual),fill='#f29d38' if ok else '#b1242e',width=2)
        x,y = p
        draw.ellipse((x-3,y-3,x+3,y+3),outline='#833600',width=1)
        x,y = actual
        draw.line((x-3,y,x+3,y),fill='#007296',width=2)
        draw.line((x,y-3,x,y+3),fill='#007296',width=2)
    sheet = Image.new('RGB',(width*2,height+103),'#f5f2ee')
    sheet.paste(combined,(0,63))
    sheet.paste(match,(width,63))
    draw = ImageDraw.Draw(sheet)
    draw.text((20,17),'A5.4 / 01  |  PDF + runtime orthographic overlay',font=ImageFont.truetype('arial.ttf',25),fill='#201e1a')
    draw.text((width+20,17),'Three.js live canvas  |  Same scale and same extents',font=ImageFont.truetype('arial.ttf',25),fill='#201e1a')
    draw.line((width,0,width,height+62),fill='#807e77',width=1)
    draw.text((20,height+73),'Brown circle: source sample.  Blue cross: measured runtime feature.  +X right, +Z up in this registered image.',font=ImageFont.truetype('arial.ttf',18),fill='#39342d')
    return sheet


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    raise SystemExit(0 if main(args.source,args.output) else 1)
