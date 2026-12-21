"""Rebuild the Phase 1 fixture from the authored A5.4 tracing, in display pixels."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'custom_components/quanyu_zhilian/data/residential-approval.fixture.json'
SOURCE = ROOT.parent / '项目资料/01_真实住宅户型_三房审批稿'
BUILD = 'mercado-type-a-p1-r4'


def world(point):
    x, y = point
    return [round((x-129)*12.192/1430-6.096, 5), round((1155-y)*9.144/1072-4.572, 5)]


def xyz(point):
    x, z = world(point)
    return [x, 0, z]


def room(key):
    return f'room:{key}'


# Finished faces. Alignment and jogs are drawn on source Type A (A5.4, detail 1).
POLYGONS = {
    'living': [(129,441),(561,441),(561,1155),(129,1155)],
    'kitchen': [(129,107),(560,107),(560,441),(129,441)],
    'bed3': [(575,616),(749,616),(749,705),(869,705),(869,1155),(575,1155)],
    'bed2': [(883,616),(1048,616),(1048,614),(1174,614),(1174,1155),(883,1155)],
    'master': [(1188,365),(1460,365),(1460,571),(1534,571),(1534,981),(1188,981)],
    'bath1': [(575,107),(878,107),(878,344),(575,344)],
    'bath2': [(1200,107),(1534,107),(1534,344),(1200,344)],
    'hall': [(561,461),(677,461),(677,358),(1174,358),(1174,514),(1034,514),(1034,603),(561,603)],
}
ANNEXES = {
    'room:hall': [[(892,107),(1187,107),(1187,344),(892,344)],[(575,358),(663,358),(663,448),(575,448)]],
    'room:bed3': [[(764,616),(869,616),(869,698),(764,698)]],
    'room:bed2': [[(1048,527),(1174,527),(1174,603),(1048,603)]],
    'room:master': [[(1474,358),(1534,358),(1534,557),(1474,557)]],
}
# ID, centreline ends, width in display pixels, rooms, opening IDs.
WALLS = [
    ('north',(117,95),(1546,95),24,'kitchen bath1 hall bath2','D1'),
    ('west',(117,83),(117,1178),24,'living kitchen',''),
    ('east',(1546,83),(1546,1178),24,'bath2 master balcony',''),
    ('south',(117,1166),(1181,1166),24,'living bed3 bed2','W1 W2-3 W2-2'),
    ('balcony-head',(1181,988),(1546,988),13,'master balcony','D6'),
    ('bed3-west',(568,610),(568,1166),14,'living bed3',''),
    ('bed3-north',(568,610),(876,610),14,'hall bed3','D2-bed3'),
    ('bed2-west',(876,610),(876,1166),14,'bed3 bed2',''),
    ('bed2-north',(876,610),(1041,610),14,'hall bed2','D2-bed2'),
    ('bed2-step',(1041,521),(1041,610),14,'hall bed2',''),
    ('bed2-closet-back',(1041,521),(1181,521),14,'hall bed2',''),
    ('bed2-closet-front',(1041,610),(1181,610),11,'bed2','D4-bed2'),
    ('bed3-closet-return',(756,610),(756,700),14,'bed3',''),
    ('bed3-closet-front',(756,700),(876,700),11,'bed3','D4-bed3'),
    ('master-west',(1181,360),(1181,1166),14,'hall bed2 master balcony','D2-master'),
    ('master-closet-front',(1467,351),(1467,564),14,'master','D4-master'),
    ('master-closet-return',(1467,564),(1546,564),14,'master',''),
    ('bath2-west',(1193,95),(1193,351),13,'hall bath2',''),
    ('bath2-south',(1181,351),(1546,351),14,'master bath2','D2-bath2'),
    ('store-south',(885,351),(1181,351),14,'hall','D2-store'),
    ('bath1-east',(885,95),(885,351),13,'hall bath1',''),
    ('bath1-west',(568,95),(568,454),14,'kitchen bath1 hall',''),
    ('bath1-south',(568,351),(885,351),14,'hall bath1','D2-bath1'),
    ('utility-south',(568,454),(671,454),14,'hall',''),
    ('utility-front',(671,351),(671,454),14,'hall','D3'),
]
# Endpoints ordered only for readability. Actual drawn open-leaf endpoints are separate.
DOORS = [
    ('D1','north',(149,95),(256,95),(149,107),(149,214),'exterior','kitchen','swing'),
    ('D2-bed3','bed3-north',(589,610),(696,610),(589,617),(589,724),'hall','bed3','swing'),
    ('D2-bed2','bed2-north',(891,610),(999,610),(891,617),(891,724),'hall','bed2','swing'),
    ('D2-master','master-west',(1181,367),(1181,475),(1188,367),(1295,367),'hall','master','swing'),
    ('D2-bath1','bath1-south',(762,351),(870,351),(870,344),(870,237),'hall','bath1','swing'),
    ('D2-bath2','bath2-south',(1299,351),(1406,351),(1299,344),(1299,237),'master','bath2','swing'),
    ('D2-store','store-south',(901,351),(1008,351),(901,344),(901,237),'hall','hall','swing'),
    ('D3','utility-front',(671,367),(671,429),(677,367),(718,408),'hall','hall','fold'),
    ('D4-bed3','bed3-closet-front',(764,700),(869,700),None,None,'bed3','bed3','slide'),
    ('D4-bed2','bed2-closet-front',(1048,610),(1174,610),None,None,'bed2','bed2','slide'),
    ('D4-master','master-closet-front',(1467,367),(1467,557),None,None,'master','master','slide'),
    ('D6','balcony-head',(1233,988),(1489,988),None,None,'master','balcony','glazed-slide'),
]
WINDOWS = [
    ('W1',(238,1166),(453,1166),'living'),
    ('W2-3',(669,1166),(776,1166),'bed3'),
    ('W2-2',(980,1166),(1087,1166),'bed2'),
]
# Bounds are XZ-oriented rectangles in plan. Model-local X = long/nominal width,
# local +Z = back/head for the bed and sofa. Turn +90° maps +Z to +X.
# The plan fixes kitchen and sanitary symbols and master bed. Reference placements fill the rest.
FURNITURE = [
    ('living-sofa','living','sofa',(488,891),(2.42,.88,.88),1.570796,'public-zone','visual'),
    ('living-table','living','table',(340,874),(1.04,.42,.68),1.570796,'public-zone','visual'),
    ('living-tv','living','console',(157,872),(1.84,1.2,.42),-1.570796,'public-zone','visual'),
    ('living-chair','living','chair',(338,1085),(.69,.78,.72),2.95,'public-zone','visual'),
    ('living-rug','living','rug',(348,896),(2.38,.012,3.11),0,'public-zone','visual'),
    ('kitchen-run','kitchen','range-run',(438,145),(1.76,.90,.60),0,'service-rooms','plan'),
    ('kitchen-peninsula','kitchen','sink-run',(366,389),(1.53,.91,.86),3.141593,'public-zone','plan'),
    ('kitchen-fridge','kitchen','fridge',(513,379),(.76,1.82,.76),3.141593,'service-rooms','plan'),
    ('bed3','bed3','bed',(696,1004),(1.02,.89,2.01),-1.570796,'bedrooms','visual'),
    ('bed2','bed2','bed',(1030,966),(1.36,.89,2.02),3.141593,'bedrooms','visual'),
    ('master-bed','master','bed',(1307,784),(1.524,.89,2.032),-1.570796,'whole-home','plan'),
    ('master-wardrobe','master','wardrobe',(1506,457),(1.58,2.10,.45),1.570796,'bedrooms','plan'),
    ('bed3-wardrobe','bed3','wardrobe',(816,654),(.84,2.10,.52),0,'bedrooms','plan'),
    ('bed2-wardrobe','bed2','wardrobe',(1111,556),(1.00,2.10,.43),0,'bedrooms','plan'),
    ('bath1-fixtures','bath1','tub',(619,255),(.69,.53,1.49),0,'service-rooms','plan'),
    ('bath2-fixtures','bath2','tub',(1245,255),(.69,.53,1.49),0,'service-rooms','plan'),
    ('bath1-toilet','bath1','toilet',(718,153),(.44,.77,.74),0,'service-rooms','plan'),
    ('bath2-toilet','bath2','toilet',(1359,153),(.44,.77,.74),0,'service-rooms','plan'),
    ('bath1-vanity','bath1','vanity',(825,143),(.91,.88,.60),0,'service-rooms','plan'),
    ('bath2-vanity','bath2','vanity',(1480,143),(.91,.88,.60),0,'service-rooms','plan'),
    ('bed3-nightstand','bed3','nightstand',(607,1088),(.40,.48,.39),0,'bedrooms','visual'),
    ('bed2-nightstand','bed2','nightstand',(1138,1075),(.42,.48,.40),0,'bedrooms','visual'),
    ('master-nightstand','master','nightstand',(1218,655),(.44,.49,.44),0,'bedrooms','visual'),
    ('balcony-planter','balcony','plant',(1495,1120),(.44,.85,.44),0,'whole-home','visual'),
]


def apertures():
    doors, windows = [], []
    for name, wall, a, b, hinge, tip, src, dest, kind in DOORS:
        ends = [xyz(a), xyz(b)]
        direction = None
        if hinge:
            axis = 0 if abs(tip[0]-hinge[0]) > abs(tip[1]-hinge[1]) else 1
            direction = ('east','south')[axis] if tip[axis] > hinge[axis] else ('west','north')[axis]
        doors.append(dict(id=name, wall=wall, endpoints=ends, kind=kind, bottom_m=0,
                          top_m=2.10, width_m=round(max(abs(v-u) for u,v in zip(*ends)),5),
                          **{'from': src if src=='exterior' else room(src), 'to': room(dest)},
                          hinge=xyz(hinge) if hinge else None, leaf_end=xyz(tip) if tip else None,
                          swing_direction=direction, source_px=[a,b,hinge,tip]))
    for name,a,b,key in WINDOWS:
        ends = [xyz(a),xyz(b)]
        windows.append(dict(id=name, wall='south', room=room(key), kind='window', endpoints=ends,
                            bottom_m=.77, top_m=2.08, width_m=round(ends[1][0]-ends[0][0],5),source_px=[a,b]))
    return doors, windows


def build(model):
    doors, windows = apertures()
    shell = [(105,83),(1558,83),(1558,988),(1188,988),(1188,1178),(105,1178)]
    balcony = [(1188,994),(1534,994),(1534,1173),(1188,1173)]
    walls = [dict(id=name,start=world(a),end=world(b),thickness_m=round(t*.00853,5),
                  kind='exterior' if name in ('north','west','east','south','balcony-head') else 'partition',
                  space_ids=[room(r) for r in rooms.split()],apertures=cuts.split(),source_px=[a,b])
             for name,a,b,t,rooms,cuts in WALLS]
    if not any(sp['id'] == room('balcony') for sp in model['spaces']):
        model['spaces'].append(dict(id=room('balcony'), key='balcony', type='room', name='阳台',
                                    parent_id=model['spaces'][0]['id'], transform=dict(position=[0,0,0],rotation=[0,0,0]),
                                    size=[1,2.8,1], ha={}))
    centers = {}
    for sp in model['spaces']:
        sp['resource_id'] = None  # Three.js generates the architecture; only furniture is a GLB resource.
        if sp['type']!='room':
            continue
        points = [world(p) for p in (balcony if sp['key'] == 'balcony' else POLYGONS[sp['key']])]
        bounds = [(min(s),max(s)) for s in zip(*points)]
        centers[sp['key']] = [(a+b)/2 for a,b in bounds]
        x,z = centers[sp['key']]
        sp['transform']['position'] = [x,0,z]
        sp['size'] = [bounds[0][1]-bounds[0][0],2.8,bounds[1][1]-bounds[1][0]]
    asset_uri = f'./assets/{BUILD}.glb'
    existing = {o['id']: o for o in model['objects']}
    model['resources'] = [{'id':'residential:refined-furniture','kind':'gltf','uri':asset_uri,'media_type':'model/gltf-binary'}]
    model['objects'] = []
    items = []
    for name, key, kind, point, size, yaw, ref, basis in FURNITURE:
        identity = f'furniture:{name}'
        x,z = world(point)
        cx,cz = centers[key]
        items.append(dict(id=identity, asset_node=name, kind=kind, center_world=[x,0,z], size_m=size,
                          space_id=room(key), resource_id='residential:refined-furniture',
                          transform=dict(position=[x-cx,0,z-cz],rotation=[0,yaw,0]),
                          rotation_y=yaw, reference=f'generated-reference/{ref}.png', basis=basis, source_px=point if basis=='plan' else None))
    metadata = model['metadata']
    model['metadata'] = dict(name=metadata['name'], origin='demo_fixture',
                             description='A5.4 Type A 图纸复描、分层墙洞、12 个门洞、3 个窗洞、阳台和 Blender 家具。',
                             updated_at='2026-12-14T00:00:00+08:00')
    model['metadata']['plan_geometry'] = dict(
        revision=BUILD, wall_height_m=2.7, section_height_m=1.18,
        outer_boundary_world_xz=[world(p) for p in shell],
        room_polygons={room(k):[world(p) for p in poly] for k,poly in POLYGONS.items()},
        room_annexes={k:[[world(p) for p in poly] for poly in group] for k,group in ANNEXES.items()},
        walls=walls, openings=doors, windows=windows,
        balcony=dict(boundary_world_xz=[world(p) for p in balcony], rail_edge_indices=[2], railing_height_m=1.05),
        furniture_reference=items,
        tracing=dict(source_sha256=hashlib.sha256((SOURCE/'floorplan-type-a-original.png').read_bytes()).hexdigest(),
                     pdf_sha256=hashlib.sha256((SOURCE/'source-original.pdf').read_bytes()).hexdigest(),
                     source='source-original.pdf:1 · A5.4 detail 1 · Three Bedroom Type A',
                     source_url='https://www.sandiego.gov/sites/default/files/2025-05/ho-25-016-mercado-apartments-attachment-9-part-3.pdf',
                     pdf_sheet='A5.4', pdf_detail=1, registration_px=[[116,94],[1546,1166]],
                     registration_m=[12.192,9.144], basis_px=[1600,1552], native_px=[1680,1630], origin_basis_px=[129,1155],
                     x_m_per_basis_px=12.192/1430, z_m_per_basis_px=9.144/1072, world_offset_xz=[-6.096,-4.572],
                     heights='approval assumptions, not measured'))
    return model


if __name__ == '__main__':
    model = build(json.loads(FIXTURE.read_text(encoding='utf-8')))
    FIXTURE.write_text(json.dumps(model, ensure_ascii=False, indent=2)+'\n',encoding='utf-8')
