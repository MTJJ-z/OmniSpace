"""Refine the editable r3 scene in place, then export only origin-relative furniture.

Run with Blender in background and pass the r4 BLEND and GLB output paths after --.
"""
import math
import struct
import sys
import tempfile
import zlib
from pathlib import Path

import bpy
import bmesh
import numpy as np
from mathutils import Vector



TAU = math.tau


def surface(name, rgb, roughness, metallic=0):
    material = bpy.data.materials.new(name)
    if not material.node_tree:
        material.use_nodes = True
    material.diffuse_color = (*rgb, 1)
    shader = next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    shader.inputs['Base Color'].default_value = (*rgb, 1)
    shader.inputs['Roughness'].default_value = roughness
    shader.inputs['Metallic'].default_value = metallic
    return material


def textured(name, color, roughness, kind, seed):
    """Make packed sRGB textures that the Blender glTF exporter can embed."""
    size = 384
    rng = np.random.default_rng(seed)
    vy, vx = np.mgrid[0:size, 0:size] * (TAU / size)
    if kind == 'oak':
        warp = vx + .19*np.sin(vy+vx*3) + .060*np.sin(vy*3+vx*4)
        fine = np.sin(warp*31 + 1.6*np.sin(warp*7))
        tone = .029*np.sin(warp*5) + .035*fine - .055*np.maximum(fine, 0)**10
        tone += .019*np.sin(warp*49 + 1.1*np.sin(vy*2))
    elif kind == 'stone':
        vein = abs(np.sin(2*vx + vy + .70*np.cos(2*vy) + .40*np.sin(3*vx)))
        tone = -.10*np.exp(-vein*33) - .035*np.exp(-vein*7)
        tone += rng.normal(0, .012, vx.shape)
    elif kind == 'brushed':
        tone = rng.normal(0, .024, (size, 1)) + .026*np.sin(vy*37) + vx*0
    else:
        count = 36 if kind == 'linen' else 26
        warp, weft = np.sin(vx*count), np.sin(vy*count)
        tone = .027*warp + .025*weft + .034*warp*weft + rng.normal(0,.011,vx.shape)
        if kind == 'rug':
            tone += .041*np.cos(6*vy)*np.sin(4*vx) + .015*np.cos(5*vx)
    srgb = np.array(list(bytes.fromhex(color)), dtype=float)/255
    pixels = np.uint8(np.clip((srgb*(1 + tone[..., None]))*255, 0, 255))
    def chunk(tag, value):
        payload = tag+value
        return struct.pack('>I',len(value)) + payload + struct.pack('>I',zlib.crc32(payload))
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / (name + '.png')
        rows = b''.join(b'\0' + row.tobytes() for row in pixels)
        path.write_bytes(b'\x89PNG\r\n\x1a\n'
                         + chunk(b'IHDR', struct.pack('>IIBBBBB',size,size,8,2,0,0,0))
                         + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))
        image = bpy.data.images.load(str(path))
        image.name = name
        image.pack()
        image.filepath = '//' + path.name
    linear = [v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in srgb]
    material = surface(name, linear, roughness, .62 if kind == 'brushed' else 0)
    nodes = material.node_tree.nodes
    texture = nodes.new('ShaderNodeTexImage')
    texture.image = image
    texture.location = (-360, 200)
    material.node_tree.links.new(texture.outputs['Color'],next(n for n in nodes if n.type == 'BSDF_PRINCIPLED').inputs['Base Color'])
    return material


def mesh_data(name, points, faces):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(points, [], faces)
    mesh.validate()
    mesh.update()
    return mesh


def local_bounds(obj):
    return tuple(max(abs(vertex.co[i]) for vertex in obj.data.vertices) for i in range(3))


def set_uv(obj, scale, vertical=False):
    mesh = obj.data
    uv = mesh.uv_layers.active or mesh.uv_layers.new()
    offset = sum(map(ord, obj.name)) % 33 / 33
    for face in mesh.polygons:
        facing = max(range(3), key=lambda axis: abs(face.normal[axis]))
        u, v = ((1,2), (0,2), (0,1))[facing]
        if vertical and facing != 2:
            u, v = v, u
        for li in face.loop_indices:
            p = mesh.vertices[mesh.loops[li].vertex_index].co
            uv.data[li].uv = (p[u]*scale + offset, p[v]*scale + offset*.67)


def assign(obj, material, scale=1.7, vertical=False):
    obj.data.materials.clear()
    obj.data.materials.append(material)
    if any(n.type == 'TEX_IMAGE' for n in material.node_tree.nodes):
        set_uv(obj, scale, vertical)


def ring_faces(count, layers, closed=False):
    faces = [] if closed else [tuple(reversed(range(count)))]
    for layer in range(layers-1):
        for i in range(count):
            a = layer*count + i
            b = layer*count + (i+1)%count
            faces.append((a,b,b+count,a+count))
    if not closed:
        faces.append(tuple(range(count*(layers-1),count*layers)))
    return faces


def add_mesh(parent, name, points, faces, material, smooth=True):
    obj = bpy.data.objects.new(name, mesh_data(name,points,faces))
    furniture.objects.link(obj)
    obj.parent = parent
    assign(obj, material)
    for face in obj.data.polygons:
        face.use_smooth = smooth
    return obj


def cord(parent, name, path, material, radius=.005, cyclic=False):
    curve = bpy.data.curves.new(name, 'CURVE')
    curve.dimensions = '3D'
    curve.bevel_depth = radius
    curve.bevel_resolution = 1
    curve.use_fill_caps = True
    poly = curve.splines.new('POLY')
    poly.points.add(len(path)-1)
    for vertex,p in zip(poly.points,path):
        vertex.co = (*p,1)
    poly.use_cyclic_u = cyclic
    obj = bpy.data.objects.new(name,curve)
    obj.data.materials.append(material)
    furniture.objects.link(obj)
    obj.parent = parent
    return obj


def outline(exponent, count=40):
    for i in range(count):
        angle = i*TAU/count
        a,b = math.cos(angle), math.sin(angle)
        yield math.copysign(abs(a)**exponent,a),math.copysign(abs(b)**exponent,b)


def soften(obj, axis, profile, material, trim=None, folds=0, exponent=.40):
    """Replace a flat block with section rings for crown, sidewall, and tuck."""
    half = local_bounds(obj)
    # Cyclic axis order maintains the outward normal for each possible thickness axis.
    u,v = (axis+1)%3, (axis+2)%3
    count = 48
    shape = list(outline(exponent,count))
    def coords(z, k):
        for a,b in shape:
            p = [0.,0.,0.]
            p[u],p[v],p[axis] = a*k*half[u], b*k*half[v], z*half[axis]
            if folds and z > .06:
                fx, fy = p[0]/half[0], p[1]/half[1]
                swell = .5 + .5*math.cos(5.4*fx + 1.15*fy + 1.4*math.sin(3*fy))
                p[axis] -= min(1,z*4)*folds*swell*(.50+.50*abs(fy))
            yield p
    points = [p for z,k in profile for p in coords(z,k)]
    old = obj.data
    obj.modifiers.clear()
    obj.data = mesh_data(obj.name + ' shaped fabric',points,ring_faces(count,len(profile)))
    if not old.users:
        bpy.data.meshes.remove(old)
    for face in obj.data.polygons:
        face.use_smooth = True
    assign(obj,material,3.2)
    if trim:
        cord(obj,'Inset welt seam',list(coords(0,.992)),trim,.0036,True)


def rounded_ring(parent, name, x, y, z, width, depth, material, line=.007, exp=.75):
    path = [(x+a*width*.5,y+b*depth*.5,z) for a,b in outline(exp,40)]
    return cord(parent,name,path,material,line,True)


def panel(obj, material, rail):
    """Keep the original door faces. Add 3 mm wide routed visual inlay at the face."""
    w,d,h = local_bounds(obj)
    path = [(a*w*.90,b*h*.91) for a,b in outline(.24,32)]
    cord(obj, 'Inset panel reveal', [(x,d+.001,z) for x,z in path], rail, .0026, True)
    assign(obj,material,1.4,True)


def puck(parent,name,x,y,z,r,height,material):
    circle = list(outline(1,20))
    pts = [(x+a*r,y+b*r,z+t) for t in (0,height) for a,b in circle]
    return add_mesh(parent,name,pts,ring_faces(len(circle),2),material,False)


def leaf(obj, number, greens):
    """Folded pointed leaves with a distinct midrib, using the old stem positions."""
    half_x,half_y,half_z = local_bounds(obj)
    points = [(0,0,-1)]
    levels = [(-.77,.43),(-.43,.88),(0,1),(.44,.78),(.79,.40)]
    for z,w in levels:
        curve = -.15 + .34*z*z + .13*z
        points += [(-w,curve+.16,z),(0,curve-.36,z),(w,curve+.16,z)]
    points += [(0,.21,1)]
    faces = [(0,2,1),(0,3,2)]
    for level in range(len(levels)-1):
        a=1+level*3
        faces.extend([(a,a+1,a+4,a+3),(a+1,a+2,a+5,a+4)])
    faces.extend([(13,14,16),(14,15,16)])
    old = obj.data
    obj.data = mesh_data('Lanceolate leaf',[(x*half_x,y*half_y,z*half_z) for x,y,z in points],faces)
    if not old.users:
        bpy.data.meshes.remove(old)
    assign(obj,greens[number%len(greens)])
    obj.modifiers.new('Leaf thickness','SOLIDIFY').thickness = .0014


PUFF = [(-.92,.07),(-1,.32),(-.97,.55),(-.79,.79),(-.48,.94),(0,1),
        (.48,.95),(.78,.82),(.96,.58),(1,.30),(.975,.07)]
DUVET = [(-.88,.08),(-.98,.59),(-.85,.87),(-.60,.97),(-.15,1),
         (.38,.975),(.72,.92),(.89,.81),(.96,.66),(.98,.49),(.96,.34),(.98,.18),(.98,.065)]
SEAT = [(-.99,.12),(-1,.63),(-.82,.91),(-.46,.983),(0,1),(.47,.987),
        (.78,.94),(.90,.83),(.96,.69),(.985,.48),(1,.23),(.993,.065)]


def configure_materials():
    return {
        'oak': textured('Natural white oak', 'A9805F', .53,'oak',7),
        'oak_light': textured('Cerused oak', 'BB9775', .59,'oak',8),
        'oak_end': textured('Oak edge and trim', '946C4A', .53,'oak',9),
        'flax': textured('Flax basketweave', 'C2AC93', .89,'linen',12),
        'white': textured('Warm ivory cotton', 'E4DACB', .83,'linen',13),
        'olive': textured('Muted olive twill', '839279', .89,'linen',14),
        'rug': textured('Oat wool weave', 'B5A592', .97,'rug',15),
        'stone': textured('Warm quartz subtle veins', 'D7CBBA', .40,'stone',16),
        'steel': textured('Satin stainless steel', 'A6A8A4', .41,'brushed',17),
        'seam': surface('Natural seam cord',(.40,.30,.22),.87),
        'olive_seam': surface('Olive seam cord',(.18,.24,.15),.91),
        'hem': surface('Ivory folded edge',(.67,.57,.44),.83),
        'paint': surface('Warm lacquer',(.72,.65,.56),.48),
        'rail': surface('Cabinet routed reveal',(.23,.156,.105),.67),
        'enamel': surface('Warm glazed porcelain',(.86,.82,.74),.25),
        'seat': surface('Satin white toilet seat',(.75,.73,.68),.30),
        'shade': surface('Warm off-white lamp paper',(.88,.77,.59),.79),
        'green1': surface('Olive outer foliage',(.12,.21,.071),.48),
        'green2': surface('Sage fresh foliage',(.22,.31,.13),.48),
        'green3': surface('Olive shaded foliage',(.065,.13,.044),.54),
        'clay': surface('Sandstone planter',(.39,.27,.17),.87),
        'ash': surface('Appliance control glass',(.042,.040,.036),.34),
    }


def sprigs(parent, mat, origin, size):
    x,y,z = origin
    for i in range(5):
        angle = TAU*i/5
        dx,dy = math.cos(angle),math.sin(angle)
        h = size*(.58+.19*(i%3))
        end = (x+dx*size*.43,y+dy*size*.43,z+h)
        cord(parent, 'Olive twig', [(x,y,z),end], mat['green3'],.0024)
        for side in (-1,1):
            v = size*side*.17
            a,b,c = end
            points = [(a-dx*size*.16,b-dy*size*.16,c-h*.34),
                      (a-v*dy,b+v*dx,c), (a+dx*size*.29,b+dy*size*.29,c+h*.12),
                      (a+v*dy,b-v*dx,c),(a,b,c+.019)]
            faces = [(j,(j+1)%4,4) for j in range(4)]
            if side<0:
                points = [(u-dx*.022,v-dy*.022,w-.045) for u,v,w in points]
            leaf_mesh = add_mesh(parent,'Olive sprig leaf',points,faces,mat['green1' if side>0 else 'green2'])
            leaf_mesh.modifiers.new('Leaf thickness','SOLIDIFY').thickness=.001


def folded_runner(obj, mat, width):
    """Sweep a bed runner across the duvet, rolling its ends down either edge."""
    _,depth,_ = local_bounds(obj)
    cross = [(-.984,-.125),(-.985,-.069),(-.972,-.012),(-.944,.015)]
    cross += [(i*.045,.019) for i in range(-20,21)]
    cross += [(.944,.015),(.972,-.012),(.985,-.069),(.984,-.125)]
    rows = 22
    def pos(f,z,t):
        wave = math.sin(f*11 + 1.8*t + .3*math.sin(13*f))
        ridge = .006*math.cos(10*t+1.6*math.sin(5*f)) + .005*wave
        return (f*width,depth*(t+.021*wave),z+ridge+.013*math.exp(-((t-.58)*7)**2))
    pts = [pos(f,z,t*2/rows-1) for f,z in cross for t in range(rows+1)]
    faces = []
    for i in range(len(cross)-1):
        for j in range(rows):
            v = i*(rows+1)+j
            faces.append((v,v+rows+1,v+rows+2,v+1))
    old = obj.data
    obj.modifiers.clear()
    obj.data = mesh_data('Woven runner with rolled edges',pts,faces)
    if not old.users:
        bpy.data.meshes.remove(old)
    for face in obj.data.polygons:
        face.use_smooth = True
    assign(obj,mat['olive'],3.2)
    obj.modifiers.new('Wool loft','SOLIDIFY').thickness = .014
    edge = obj.modifiers.new('Bound edge','BEVEL')
    edge.width = .004
    edge.segments = 2
    for t in (-.88,-.80,.84):
        cord(obj,'Cross-woven blanket stripe',[pos(f,z+.001,t) for f,z in cross],mat['hem'],.0035)


def arch_spout(root,mat,post):
    # Retain the r3 mixer post as a placement landmark and replace the straight spout.
    a,b,c = post.location
    high = c+local_bounds(post)[2]
    for obj in root.children:
        if obj.name.startswith(('Mixer neck','Mixer nozzle')):
            bpy.data.objects.remove(obj,do_unlink=True)
    arc = [(a,b+.083*(1-math.cos(i*math.pi/28)),high+.083*math.sin(i*math.pi/28)) for i in range(29)]
    cord(root,'Mixer neck',arc,mat['steel'],.014)
    puck(root,'Mixer nozzle',a,b+.166,high-.042,.018,.046,mat['steel'])
    puck(root,'Mixer escutcheon',a,b,high-.182,.030,.011,mat['steel'])


def balcony_foliage(root,mat):
    # Dense low leaves fill the open crown without expanding the pot's footprint.
    for i in range(12):
        a=i*TAU/12
        dx,dy=math.cos(a),math.sin(a)
        size=.154+.029*math.cos(a*4)
        height=.154+.044*math.sin(a*3)
        points=[]
        for j in range(9):
            t=j/8
            length=.017+t*size
            width=.032*math.sin(t*math.pi)**.64+.0005
            z=.294+height*math.sin(t*2.08)
            for k in (-1,0,1):
                points.append((dx*length-k*dy*width,dy*length+k*dx*width,z+.008*abs(k)))
        faces=[(3*j+k,3*j+k+3,3*j+k+4,3*j+k+1) for j in range(8) for k in (0,1)]
        blade=add_mesh(root,'Arching blade',points,faces,mat['green'+str(i%3+1)])
        blade.modifiers.new('Leaf thickness','SOLIDIFY').thickness=.0008


def refine(root, mat):
    parts = {obj.name:obj for obj in root.children}
    is_bed = root.name in {'bed2','bed3','master-bed'}
    for name,obj in sorted(parts.items()):
        name = name.split('.')[0]
        if name in {'Pressed stainless sink','Glazed vanity basin'}:
            # r3 capped the outside flange above the drain. Uncap it, then give
            # the open basin real wall thickness so the bowl stays visible in glTF.
            bm = bmesh.new()
            bm.from_mesh(obj.data)
            bm.verts.index_update()
            cap = next(face for face in bm.faces if len(face.verts)==48 and max(v.index for v in face.verts)==47)
            bm.faces.remove(cap)
            bm.to_mesh(obj.data)
            bm.free()
            obj.modifiers.new('Basin wall thickness','SOLIDIFY').thickness = .002
        if name.startswith(('Loose back cushion','Back pad')):
            olive = root.name == 'living-chair'
            soften(obj,1,PUFF,mat['olive' if olive else 'white'],mat['olive_seam' if olive else 'seam'])
        elif name == 'Seat cushion':
            olive = root.name == 'living-chair'
            soften(obj,2,SEAT,mat['olive' if olive else 'white'],mat['olive_seam' if olive else 'seam'])
        elif name in {'Soft arm','Backrest','Upholstered headboard','Upholstered base'}:
            axis = {'Soft arm':0,'Backrest':1,'Upholstered headboard':1,'Upholstered base':2}[name]
            soften(obj,axis,SEAT,mat['flax'],exponent=.26)
        elif name in {'Linen throw pillow','Filled linen pillow'}:
            is_living = name == 'Linen throw pillow'
            olive = is_living and obj.location.x > 0
            # r3's decorative pillows are scaled spheres with a unit local box.
            if is_living:
                obj.rotation_euler.x = -.35
                scale = obj.scale.copy()
                for vertex in obj.data.vertices:
                    vertex.co = tuple(x*s for x,s in zip(vertex.co,scale))
                obj.scale = (1,1,1)
                obj.data.update()
            soften(obj,1 if is_living else 2,PUFF,mat['olive' if olive else 'flax'],
                   mat['olive_seam' if olive else 'hem'],exponent=.46)
        elif name == 'Sage throw':
            base = next(o for o in root.children if o.name.startswith('Oak platform'))
            folded_runner(obj,mat,local_bounds(base)[0])
        elif name == 'Soft duvet':
            soften(obj,2,DUVET,mat['white'],mat['hem'],folds=.022,exponent=.26)
            w,d,t = local_bounds(obj)
            for sign in (-1,1):
                cord(obj,'Duvet turned hem',[(w*x/12*.91,sign*d*(.81+.008*math.sin(x)),t*.79)
                                              for x in range(-12,13)],mat['hem'],.0034)
        elif name == 'Piped mattress':
            soften(obj,2,SEAT,mat['white'],mat['hem'],exponent=.25)
        elif name == 'Low-pile woven rug':
            assign(obj,mat['rug'],1.05)
        elif name == 'Woven border':
            assign(obj,mat['hem'])
        elif name in {'Panel door','Upper timber door','Flush fronts','Drawer front','Shaker door'}:
            panel(obj,mat['oak_light' if name != 'Shaker door' else 'paint'],mat['rail'] if name != 'Shaker door' else mat['hem'])
        elif name in {'Oak bedside case','Oak wardrobe case','Oak platform','Oval oak top','Oak media cabinet',
                      'Upper oak cabinetry','Bentwood arm','Tapered oak foot','Splayed frame leg',
                      'Splayed turned leg','Turned bed leg','Recessed toe kick'}:
            assign(obj,mat['oak_end' if name == 'Recessed toe kick' else 'oak'],vertical='case' in name)
        elif name.startswith(('Quartz countertop','Counter rim','Counter side')):
            assign(obj,mat['stone'],1.05)
        elif name.startswith(('Pressed stainless','Mixer','Brushed stainless','Refrigerator housing',
                              'Brushed pull','Vertical satin','Shower head','Shower arm','Shower riser')):
            assign(obj,mat['steel'],2)
        elif name.startswith(('Porcelain bowl','Glazed vanity basin','Cistern','Enamel bathtub','Pedestal','Bowl to')):
            assign(obj,mat['enamel'])
        elif name == 'Unglazed planter':
            assign(obj,mat['clay'])
            for height,diameter in [(.265,.383),(.287,.390)]:
                rounded_ring(root,'Thrown stoneware lip',0,0,height,diameter,diameter,mat['hem'],.003,1)
        elif name == 'Plant leaf':
            leaf(obj,sum(ord(c) for c in obj.name),[mat['green1'],mat['green2'],mat['green3']])
        elif name == 'Pleated lamp shade':
            # Keep extent and placement of the old shade. Add folds to its paper wall.
            w,_,t = local_bounds(obj)
            center = obj.location.copy()
            count = 48
            vertices = []
            for height,radius in [(-t,w),(-t*.92,w), (t*.92,w*.67),(t,w*.67)]:
                for i in range(count):
                    a = i*TAU/count
                    r = radius*(1 if i%2 == 0 else .88)
                    vertices.append((center.x+r*math.cos(a),center.y+r*math.sin(a),center.z+height))
            old = obj.data
            obj.data = mesh_data('Fluted paper shade',[tuple(Vector(p)-center) for p in vertices],ring_faces(count,4))
            assign(obj,mat['shade'])
            if not old.users:
                bpy.data.meshes.remove(old)
    if root.name == 'balcony-planter':
        balcony_foliage(root, mat)
    if root.name == 'kitchen-peninsula' or root.name.endswith('vanity'):
        arch_spout(root,mat,next(o for o in root.children if o.name.startswith('Mixer post')))
    if root.name == 'living-table':
        sprigs(root,mat,(-.22,-.08,.503),.176)
    if root.name == 'kitchen-run':
        puck(root,'Herb planter',-.716,-.087,.901,.064,.109,mat['clay'])
        sprigs(root,mat,(-.716,-.087,1.008),.144)
        oven = next(obj for obj in root.children if obj.name.startswith('Oven viewing glass'))
        x,y,z = oven.location
        cord(root,'Oven brushed bar handle',[(x-.218,y+.018,z+.125),(x+.218,y+.018,z+.125)],mat['steel'],.012)
        cord(root,'Oven control strip',[(x-.236,y+.006,z+.184),(x+.236,y+.006,z+.184)],mat['ash'],.019)
        for dx in [-.183,.183]:
            cord(root,'Oven knob',[(x+dx,y+.01,z+.184),(x+dx,y+.027,z+.184)],mat['steel'],.016)
    elif root.name.startswith('bath'):
        bowl = next((o for o in root.children if o.name.startswith('Porcelain bowl')),None)
        basin = next((o for o in root.children if o.name.startswith('Glazed vanity basin')),None)
        if bowl:
            rounded_ring(root,'Separate soft-close seat',0,.112,.453,.374,.420,mat['seat'],.019)
        if basin:
            puck(root,'Glass soap pump',-.367,.058,.881,.035,.135,mat['green3'])
            puck(root,'Pump collar',-.367,.058,1.016,.015,.025,mat['steel'])
            cord(root,'Soap pump', [(-.367,.058,1.046),(-.32,.058,1.046)],mat['steel'],.006)
            low = min(v.co.z for v in basin.data.vertices)
            puck(root,'Vanity drain cap',0,0,low+.002,.029,.006,mat['steel'])
            cord(root,'Single-lever mixer handle',[(.006,-.207,.999),(.054,-.205,.999)],mat['steel'],.008)
        if root.name.endswith('fixtures'):
            head = next(o for o in root.children if o.name.startswith('Shower head'))
            x,y,z = head.location
            inset = [(x+a*.054,y+b*.054,z-.020) for a,b in outline(1,40)]
            cord(root,'Shower face ring',inset,mat['ash'],.0031,True)
    if is_bed:
        platform = next(o for o in root.children if o.name.startswith('Oak platform'))
        # Accent pillow lies against the original pillows. It remains inside the bed footprint.
        pillow = next(o for o in root.children if o.name.startswith('Filled linen pillow'))
        w,d,h = local_bounds(platform)
        cushion = bpy.data.objects.new('Accent bolster',pillow.data.copy())
        furniture.objects.link(cushion)
        cushion.parent = root
        cushion.location = (0,-d*.376,.663)
        cushion.rotation_euler.x = -.35
        for vertex in cushion.data.vertices:
            vertex.co.x *= .84
            vertex.co.y *= .61
            vertex.co.z *= .91
        soften(cushion,2,PUFF,mat['olive'],mat['olive_seam'],.010,.42)
        obj = next(o for o in root.children if o.name.startswith('Upholstered headboard'))
        w,d,h = local_bounds(obj)
        for x in [-w*.47,w*.47]:
            cord(obj,'Headboard stitched channel',[(x,d*.95,-h*.70),(x,d*.98,0),(x,d*.95,h*.70)],mat['seam'],.003)


def run(blend_path, glb_path):
    global furniture
    scene = bpy.context.scene
    assert scene.get('quanyu_build') == 'mercado-type-a-p1-r3', scene.get('quanyu_build')
    furniture = bpy.data.collections['Editable Furniture']
    roots = [obj for obj in furniture.objects if obj.parent is None]
    assert len(roots) == 24
    material = configure_materials()
    for root in roots:
        refine(root,material)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                view = area.spaces.active
                view.overlay.show_overlays = False
                view.shading.color_type = 'MATERIAL'
                view.shading.show_cavity = True
                view.shading.cavity_type = 'BOTH'
                view.shading.show_shadows = True
                view.region_3d.view_distance = 17.5
    scene['quanyu_build'] = 'mercado-type-a-p1-r4'
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.object.select_all(action='DESELECT')
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    for obj in roots:
        # The fixture supplies placements at runtime.
        obj.location = (0,0,0)
        obj.rotation_euler = (0,0,0)
        obj.scale = (1,1,1)
    # Real editable bevel curves are saved above. Convert only the export copy to meshes.
    curves = [obj for obj in furniture.objects if obj.type == 'CURVE']
    for obj in curves:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = curves[0]
    bpy.ops.object.convert(target='MESH')
    for obj in furniture.objects:
        obj.select_set(True)
    bpy.ops.export_scene.gltf(filepath=str(glb_path),export_format='GLB',export_yup=True,
                              export_apply=True,export_extras=True,use_selection=True)


if __name__ == '__main__':
    run(*(Path(arg) for arg in sys.argv[sys.argv.index('--')+1:]))
