"""Build editable Type A furniture and import the Three.js full-height architecture."""
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Euler, Vector


def srgb(value):
    return value / 12.92 if value < .04045 else ((value+.055)/1.055)**2.4


def material(name, color, roughness=.65, metallic=0):
    mat = bpy.data.materials.new(name)
    rgb = tuple(srgb(int(color[i:i+2],16)/255) for i in (0,2,4)) if isinstance(color,str) else color[:3]
    mat.diffuse_color = (*rgb,1)
    mat.use_nodes = True
    p = mat.node_tree.nodes.get('Principled BSDF')
    p.inputs['Base Color'].default_value = (*rgb,1)
    p.inputs['Roughness'].default_value = roughness
    p.inputs['Metallic'].default_value = metallic
    if isinstance(color,list) and color[3] < 1:
        p.inputs['Alpha'].default_value = color[3]
    return mat


def put(obj,name,mat):
    obj.name = name
    for col in list(obj.users_collection):
        col.objects.unlink(obj)
    collection.objects.link(obj)
    obj.parent = parent
    obj.data.materials.append(mat)
    return obj


def bevel(obj,radius,segments=3):
    if radius:
        m = obj.modifiers.new('Edge radius','BEVEL')
        m.width = radius
        m.segments = segments
        n = obj.modifiers.new('Weighted corner normals','WEIGHTED_NORMAL')
        n.keep_sharp = True
    return obj


# The asset uses Blender Z-up here. Coordinate arguments are X, height and plan-depth.
def point(x,h,z):
    return (x,-z,h)


def block(name,x,h,z,w,t,d,mat,r=.025):
    bpy.ops.mesh.primitive_cube_add(size=1, location=point(x,h,z))
    o = bpy.context.object
    o.dimensions = (w,d,t)
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    return bevel(put(o,name,mat),min(r,min(w,t,d)*.46))


def ellipse(name,x,h,z,w,t,d,mat):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24,ring_count=12,location=point(x,h,z))
    o = bpy.context.object
    o.scale = (w/2,d/2,t/2)
    put(o,name,mat)
    for face in o.data.polygons:
        face.use_smooth = True
    return o


def tube(name,a,b,r1,r2,mat,vertices=16):
    a,b = Vector(point(*a)),Vector(point(*b))
    bpy.ops.mesh.primitive_cone_add(vertices=vertices,radius1=r1,radius2=r2,depth=(b-a).length,location=(a+b)/2)
    o = bpy.context.object
    o.rotation_euler = (b-a).to_track_quat('Z','Y').to_euler()
    put(o,name,mat)
    for face in o.data.polygons:
        if len(face.vertices)==4:
            face.use_smooth = True
    return o


def dish(name, x,z, rings, mat, exponent=1):
    """Continuous recessed basin. Ring tuples are (width, depth, height)."""
    count = 48
    vertices = []
    for w,d,h in rings:
        for i in range(count):
            a = i*math.tau/count
            c,s = math.cos(a),math.sin(a)
            vertices.append(point(x+math.copysign(abs(c)**exponent,c)*w/2,h,z+math.copysign(abs(s)**exponent,s)*d/2))
    faces = []
    for ring in range(len(rings)-1):
        for i in range(count):
            a = ring*count+i
            b = ring*count+(i+1)%count
            faces.append((b,a,a+count,b+count))
    # Normal is upward for the centre floor and interior faces, downward underneath.
    faces.append(tuple(reversed(range(count*(len(rings)-1),count*len(rings)))))
    faces.append(tuple(range(count)))
    data = bpy.data.meshes.new(name)
    data.from_pydata(vertices,[],faces)
    data.update()
    for f in data.polygons:
        f.use_smooth = len(f.vertices)==4
    return put(bpy.data.objects.new(name,data),name,mat)


def sofa(w,h,d):
    block('Upholstered base',0,.23,0,w,.31,d,linen,.10)
    block('Backrest',0,.60,d*.385,w*.93,.52,d*.20,linen,.085)
    for index in [-1,0,1]:
        x = index*w*.278
        block('Seat cushion',x,.430,-.087,w*.27,.19,d*.68,ivory,.079)
        pad = block('Loose back cushion',x,.66,d*.28,w*.265,.36,.18,ivory,.077)
        pad.rotation_euler.x = -.16
    for side in (-1,1):
        block('Soft arm',side*w*.455,.50,-.01,w*.09,.35,d*.92,linen,.075)
        ellipse('Linen throw pillow',side*w*.30,.64,d*.125,.34,.31,.125,sage if side==1 else sand).rotation_euler.y = side*.22
        for z in [-d*.32,d*.32]:
            tube('Tapered oak foot',(side*w*.42,.006,z),(side*w*.40,.12,z),.025,.037,oak)


def table(w,h,d):
    dish('Oval oak top',0,0,[(w*.91,d*.91,h-.058),(w,d,h-.044),(w,d,h-.017),(w*.97,d*.97,h)],oak)
    for sx,sz in [(-1,-1),(1,-1),(0,1)]:
        tube('Splayed turned leg',(sx*w*.34,.008,sz*d*.37),(sx*w*.28,h-.045,sz*d*.27),.022,.036,oak_dark)
    block('Stoneware book',.19,h+.012,-.09,.22,.024,.15,ivory,.008).rotation_euler.z=.24
    ellipse('Ceramic bud vase',-.22,h+.052,.08,.088,.104,.088,sage)


def chair(w,h,d):
    for a in (-1,1):
        for z in (-1,1):
            tube('Splayed frame leg',(a*w*.44,.002,z*d*.45),(a*w*.37,.42,z*d*.34),.018,.025,oak)
        tube('Bentwood arm',(a*w*.42,.56,-d*.39),(a*w*.40,.68,d*.35),.022,.023,oak)
    block('Seat cushion',0,.39,-.055,w*.81,.17,d*.70,sage,.08)
    block('Back pad',0,.61,d*.326,w*.79,.33,.18,sage,.077).rotation_euler.x=-.24


def rug(w,h,d):
    block('Low-pile woven rug',0,h/2,0,w,h,d,sand,.006)
    for side in (-1,1):
        block('Woven border',side*w*.476,h+.0006,0,w*.012,.001,d*.965,linen,.0003)
        block('Woven border',0,h+.0006,side*d*.476,w*.965,.001,d*.012,linen,.0003)


def console(w,h,d):
    block('Oak media cabinet',0,.24,0,w,.35,d,oak,.035)
    for i in [-1,0,1]:
        block('Flush fronts',i*w*.326,.23,-d*.498,w*.308,.31,.022,oak_dark,.015)
    block('Television bezel',0,.86,.06,w*.80,.63,.034,graphite,.017)
    block('Television glass',0,.86,.04,w*.783,.602,.007,display,.004)
    for x in [-.45,.45]:
        block('Television stand',x,.435,.06,.15,.04,.18,graphite,.009)


def cabinet(w,h,d,slots=3,recess=.085):
    block('Recessed toe kick',0,.055,.05,w*.95,.11,d*.77,oak_dark,.014)
    block('Cabinet carcass',0,(h-recess+.11)/2,0,w*.985,h-recess-.11,d*.95,linen,.013)
    for i in range(slots):
        x=w*((i+.5)/slots-.5)
        block('Shaker door',x,h*.49,-d*.482,w/slots-.021,h*.70,.036,ivory,.012)
        block('Brushed pull',x,h*.73,-d*.507,min(.13,w/slots-.07),.014,.018,steel,.005)


def range_run(w,h,d):
    cabinet(w,h,d)
    block('Quartz countertop',0,h-.035,0,w,.07,d,quartz,.011)
    block('Ceramic cooktop',-.13,h+.003,0,w*.47,.019,d*.78,graphite,.014)
    for x in [-.27,.01]:
        for z in [-.115,.115]:
            tube('Raised induction ring',(x,h+.014,z),(x,h+.019,z),.077,.077,steel)
            tube('Induction plate',(x,h+.019,z),(x,h+.024,z),.063,.063,graphite)
    block('Oven door',-.139,.48,-d*.507,w*.34,.43,.040,steel,.012)
    block('Oven viewing glass',-.139,.49,-d*.532,w*.29,.30,.01,graphite,.01)
    block('Upper oak cabinetry',.29,1.67,.105,w*.62,.59,d*.56,oak,.018)
    for x in [.035,.54]:
        block('Upper timber door',x,1.67,-.080,w*.29,.54,.033,oak_dark,.008)


def faucet(x,h,z):
    tube('Mixer post',(x,h,z),(x,h+.18,z),.019,.016,steel)
    tube('Mixer neck',(x,h+.18,z),(x,h+.18,z-.111),.015,.015,steel)
    tube('Mixer nozzle',(x,h+.18,z-.111),(x,h+.148,z-.111),.017,.017,steel)


def counter(w,h,d,mat):
    # Four edge strips retain a genuine sink recess.
    for s in [-1,1]:
        block('Counter side',s*w*.423,h-.035,0,w*.154,.07,d,mat,.012)
        block('Counter rim',0,h-.035,s*d*.426,w*.696,.07,d*.148,mat,.012)


def sink_run(w,h,d):
    cabinet(w,h,d,2,recess=.147)
    counter(w,h,d,quartz)
    for x in [-w*.174,w*.174]:
        dish('Pressed stainless sink',x,0,[(w*.348,d*.71,h-.061),(w*.348,d*.71,h),(w*.303,d*.623,h),(w*.251,d*.535,h-.11),(w*.198,d*.433,h-.134)],steel,.42)
        tube('Sink drain',(x,h-.133,0),(x,h-.13,0),.029,.029,graphite)
    faucet(0,h,d*.36)


def fridge(w,h,d):
    block('Refrigerator housing',0,h/2,0,w,h,d*.90,steel,.045)
    for y,t in [(h*.30,h*.60),(h*.802,h*.385)]:
        block('Brushed stainless door',0,y,-d*.445,w*.98,t,d*.11,steel,.026)
        block('Recessed handle',-w*.35,y,-d*.501,.026,t*.63,.02,graphite,.008)


def bed(w,h,d):
    block('Oak platform',0,.17,0,w,.21,d,oak,.045)
    block('Upholstered headboard',0,h*.57,d*.466,w,h*.80,.13,linen,.057)
    block('Piped mattress',0,.36,-d*.035,w*.955,.23,d*.90,ivory,.095)
    block('Soft duvet',0,.492,-d*.144,w*.944,.13,d*.68,ivory,.061)
    block('Sage throw',0,.566,-d*.318,w*.96,.035,d*.209,sage,.016)
    for x in ([-w*.225,w*.225] if w>1.1 else [0]):
        block('Filled linen pillow',x,.54,d*.276,w*(.40 if w>1.1 else .65),.15,.38,sand,.071)
        for z in [-d*.38,d*.34]:
            tube('Turned bed leg',(x,.006,z),(x,.112,z),.025,.036,oak_dark)


def wardrobe(w,h,d):
    block('Oak wardrobe case',0,h*.502,0,w,h*.996,d,oak,.019)
    for s in [-1,1]:
        block('Panel door',s*w*.25,h*.51,-d*.492,w*.47,h*.935,.027,oak_dark,.013)
        block('Vertical satin pull',s*w*.088,h*.51,-d*.542,.021,.23,.021,steel,.008)


def tub(w,h,d):
    dish('Enamel bathtub shell',0,0,[(w*.88,d*.88,.055),(w*.99,d*.995,.14),(w,d,h-.022),(w*.98,d*.983,h),(w*.78,d*.88,h),(w*.72,d*.79,h-.076),(w*.64,d*.70,.125),(w*.53,d*.60,.095)],ceramic,.39)
    tube('Tub drainage fitting',(0,.096,-d*.39),(0,.104,-d*.39),.034,.034,steel)
    tube('Shower riser',(-w*.40,h-.005,d*.43),(-w*.40,1.93,d*.43),.014,.014,steel)
    tube('Shower arm',(-w*.40,1.93,d*.43),(-w*.40,1.93,d*.25),.014,.014,steel)
    tube('Shower head',(-w*.40,1.886,d*.25),(-w*.40,1.925,d*.25),.080,.065,steel)


def shower_screen(w):
    # Bath 2 keeps its plan tub. A short glass screen and clips implement
    # the matching visual cues from the service-room reference.
    x, z = w*.46, .411
    block('Shower screen glass',x,1.125,z,.013,1.19,.55,shower_glass,.004)
    block('Shower screen top rail',x,1.727,z,.027,.027,.56,steel,.004)
    for elevation in (.59,1.42):
        block('Shower screen clip',x,elevation,z+.26,.036,.048,.039,steel,.007)


def toilet(w,h,d):
    ellipse('Pedestal',0,.128,.05,w*.53,.255,d*.55,ceramic)
    ellipse('Bowl to cistern connection',0,.31,d*.243,w*.54,.27,d*.24,ceramic)
    dish('Porcelain bowl',0,-d*.153,[(w*.62,d*.42,.20),(w*.94,d*.65,.32),(w,d*.68,.413),(w*.985,d*.665,.449),(w*.72,d*.50,.453),(w*.57,d*.41,.34),(w*.40,d*.33,.26)],ceramic)
    block('Cistern',0,.60,d*.32,w*.86,.30,d*.30,ceramic,.052)
    block('Cistern lid',0,.753,d*.32,w*.88,.035,d*.31,ceramic,.014)
    tube('Dual flush fitting',(0,.771,d*.32),(0,.78,d*.32),.025,.025,steel)


def vanity(w,h,d):
    cabinet(w,h,d,2,recess=.147)
    counter(w,h,d,quartz)
    dish('Glazed vanity basin',0,0,[(w*.69,d*.71,h-.052),(w*.69,d*.71,h+.013),(w*.63,d*.64,h+.013),(w*.46,d*.48,h-.106),(w*.37,d*.41,h-.111)],ceramic,.47)
    faucet(0,h,d*.36)


def nightstand(w,h,d):
    block('Oak bedside case',0,h*.37,0,w,h*.64,d,oak,.038)
    block('Drawer front',0,h*.40,-d*.475,w*.90,h*.40,.027,oak_dark,.015)
    block('Drawer pull',0,h*.40,-d*.516,.092,.014,.018,steel,.005)
    tube('Lamp stand',(0,h*.69,0),(0,h*.99,0),.021,.015,oak_dark)
    tube('Pleated lamp shade',(0,h*.963,0),(0,h*1.31,0),.115,.077,ivory,24)


def plant(w,h,d):
    dish('Unglazed planter',0,0,[(w*.71,d*.71,.002),(w*.89,d*.89,.28),(w*.86,d*.86,.302),(w*.73,d*.73,.302),(w*.73,d*.73,.258),(w*.45,d*.45,.22)],sand)
    tube('Soil surface',(0,.251,0),(0,.257,0),w*.365,w*.365,oak_dark,24)
    for i in range(8):
        a=i*2.4
        x,z = math.cos(a)*w*.32,math.sin(a)*d*.32
        y=.49+i*.038
        tube('Leaf stem',(0,.25,0),(x,y,z),.006,.003,sage,8)
        leaf = ellipse('Plant leaf',x,y,z,.068,.21,.031,moss)
        leaf.rotation_euler = Euler((.25,.60,a))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--fixture',type=Path,required=True)
    p.add_argument('--architecture',type=Path,required=True)
    p.add_argument('--blend',type=Path,required=True)
    p.add_argument('--glb',type=Path,required=True)
    args = p.parse_args(sys.argv[sys.argv.index('--')+1:])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = 'METRIC'
    bpy.context.preferences.filepaths.save_version = 0
    model = json.loads(args.fixture.read_text(encoding='utf8'))
    plan = model['metadata']['plan_geometry']
    scene['quanyu_build'] = plan['revision']
    collection = bpy.data.collections.new('Editable Furniture')
    scene.collection.children.link(collection)
    palette = {'oak':'A67C56','oak_dark':'8C694B','ivory':'EEE7DB','linen':'D7C8B7','sand':'B8A18A','sage':'8B947C','moss':'586D49','quartz':'E0D7C9','ceramic':'F5F3EA','steel':'898F8C','graphite':'363839','display':'272E31'}
    globals().update({name: material(name.capitalize(),color,.31 if name in ('steel','ceramic','display') else .73,.46 if name=='steel' else 0) for name,color in palette.items()})
    shower_glass = material('Satin shower glass',[.69,.80,.78,.24],.18)
    recipes = {'sofa':sofa,'table':table,'console':console,'rug':rug,'chair':chair,'range-run':range_run,'sink-run':sink_run,'fridge':fridge,'bed':bed,'wardrobe':wardrobe,'tub':tub,'toilet':toilet,'vanity':vanity,'nightstand':nightstand,'plant':plant}
    roots = {}
    for item in plan['furniture_reference']:
        parent = bpy.data.objects.new(item['asset_node'],None)
        collection.objects.link(parent)
        parent['quanyu_object_id'] = item['id']
        roots[item['id']] = parent
        recipes[item['kind']](*item['size_m'])
        if item['asset_node'] == 'bath2-fixtures':
            shower_screen(item['size_m'][0])
    args.glb.parent.mkdir(parents=True,exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=str(args.glb),export_format='GLB',export_yup=True,export_apply=True,export_extras=True)
    for item in plan['furniture_reference']:
        root = roots[item['id']]
        root.location = point(*item['center_world'])
        root.rotation_euler.z = item['rotation_y']
    parent = None
    building = bpy.data.collections.new('Three.js Architecture · Full Height')
    scene.collection.children.link(building)
    layers = {}
    shell_materials = {}
    for item in json.loads(args.architecture.read_text(encoding='utf8')):
        layer = item['group'] or 'Slab'
        if layer not in layers:
            layers[layer] = bpy.data.collections.new(layer)
            building.children.link(layers[layer])
        collection = layers[layer]
        token = tuple(item['color'])
        if token not in shell_materials:
            shell_materials[token] = material(f'Architecture {len(shell_materials)+1}',item['color'])
        mesh = bpy.data.meshes.new(item['name'])
        mesh.from_pydata(item['vertices'],[],item['faces'])
        mesh.update()
        put(bpy.data.objects.new(item['name'],mesh),item['name'],shell_materials[token])
    for obj in bpy.context.selected_objects:
        obj.select_set(False)
    for screen in bpy.data.screens:
        for a in screen.areas:
            if a.type=='VIEW_3D':
                a.spaces.active.region_3d.view_distance = 21
                a.spaces.active.region_3d.view_rotation = Euler((.7,0,.27)).to_quaternion()
                a.spaces.active.shading.color_type = 'MATERIAL'
    bpy.ops.wm.save_as_mainfile(filepath=str(args.blend))
