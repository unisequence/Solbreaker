"""Build original shop and daily chest illustrations in Blender 5.2.2 LTS.

    blender -b -noaudio --factory-startup --python-exit-code 1 \
        -P tools/render_market_icons.py -- [--only 3001 3008] [--output DIR]

Cycles CPU, no add-ons, reference images, fonts or external textures. The
default output directory is solbreaker/assets. Run in background mode only,
as we start with a clean scene for each product. Front = -Y, up = +Z.
"""
import argparse
from math import cos, pi, radians, sin, sqrt
from pathlib import Path
import random
import struct
import sys
import tempfile

import bpy
from mathutils import Vector

BOTH = (-1, 1)


def rgb(code):
    def linear(channel):
        v = channel / 255
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4

    return tuple(map(linear, bytes.fromhex(code))) + (1.,)


def material(name, color, metal=.62, rough=.32, *, glow=0, coat=.16, grain=0):
    mat = bpy.data.materials.new(name)
    nodes = mat.node_tree.nodes
    surface = nodes['Principled BSDF']
    values = surface.inputs
    values['Base Color'].default_value = rgb(color)
    values['Metallic'].default_value = metal
    values['Roughness'].default_value = rough
    values['Coat Weight'].default_value = coat
    values['Coat Roughness'].default_value = .2
    if glow:
        values['Emission Color'].default_value = rgb(color)
        values['Emission Strength'].default_value = glow
    if grain:
        link = mat.node_tree.links.new
        tex = nodes.new('ShaderNodeTexNoise')
        tex.inputs['Scale'].default_value = 115
        tex.inputs['Detail'].default_value = 3
        link(nodes.new('ShaderNodeTexCoord').outputs['Object'], tex.inputs['Vector'])
        bump = nodes.new('ShaderNodeBump')
        bump.inputs['Strength'].default_value = grain
        bump.inputs['Distance'].default_value = .012
        link(tex.outputs['Fac'], bump.inputs['Height'])
        link(bump.outputs[0], values['Normal'])
    return mat


def hardware():
    global rubber, iron, steel, silver, gold, brass
    rubber = material('Gaskets', '0e131f', .06, .53, coat=0)
    iron = material('Iron', '303744', .81, .32, grain=.12)
    steel = material('Tool steel', '77859a', .8, .27, grain=.09)
    silver = material('Bright nickel', 'd4e4f7', .83, .235)
    gold = material('Polished gold', 'ffb32f', .82, .22, coat=.32)
    brass = material('Antique brass', 'b66a24', .7, .33, grain=.14)


def mesh(mat, vertices, faces, center=(0, 0, 0), bevel=0, segments=4):
    data = bpy.data.meshes.new(mat.name)
    data.from_pydata(vertices, [], faces)
    data.update()
    obj = bpy.data.objects.new(mat.name, data)
    bpy.context.collection.objects.link(obj)
    obj.location = center
    data.materials.append(mat)
    if bevel:
        rounding = obj.modifiers.new('Machined edges', 'BEVEL')
        rounding.width = bevel
        rounding.segments = segments
        rounding.harden_normals = True
        normal = obj.modifiers.new('Flat faces', 'WEIGHTED_NORMAL')
        normal.keep_sharp = True
    return obj


def prism(mat, center, profile, depth, axis='z', bevel=.018, segments=4):
    """Extrude a CCW profile in the XY (lid), XZ (front) or YZ (side) plane."""
    n = len(profile)
    vertices = []
    for sign in BOTH:
        h = sign * depth * .5
        for u, v in profile:
            vertices.append((u, v, h) if axis == 'z' else
                            (u, -h, v) if axis == 'y' else (h, u, v))
    faces = [list(reversed(range(n))), list(range(n, 2 * n))]
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, j + n, i + n))
    return mesh(mat, vertices, faces, center, bevel, segments)


def rect(width, height, cut=0):
    x, y = width / 2, height / 2
    if not cut:
        return [(-x, -y), (x, -y), (x, y), (-x, y)]
    return [(-x+cut, -y), (x-cut, -y), (x, -y+cut), (x, y-cut),
            (x-cut, y), (-x+cut, y), (-x, y-cut), (-x, -y+cut)]


def box(mat, center, size, bevel=.025, cut=0, axis='z'):
    w, d, h = size
    u, v, depth = (w, d, h) if axis == 'z' else (w, h, d) if axis == 'y' else (d, h, w)
    return prism(mat, center, rect(u, v, cut), depth, axis, bevel)


def disk(mat, center, radius, length, axis='z', bevel=.012, n=48, phase=0):
    ring = [(radius * cos(phase + 2*pi*i/n), radius * sin(phase + 2*pi*i/n)) for i in range(n)]
    return prism(mat, center, ring, length, axis, bevel)


def beam(mat, a, b, width, thickness=None, bevel=.012):
    a, b = Vector(a), Vector(b)
    vec = b - a
    if thickness is None:
        obj = disk(mat, (a+b)/2, width/2, vec.length, bevel=bevel, n=24)
    else:
        obj = box(mat, (a+b)/2, (width, thickness, vec.length), bevel)
    obj.rotation_mode = 'QUATERNION'
    obj.rotation_quaternion = vec.to_track_quat('Z', 'Y')
    return obj


def fastener(center, axis='y', radius=.045, mat=None):
    """Flanged socket head with a recessed hex."""
    v = Vector(dict(x=(1, 0, 0), y=(0, -1, 0), z=(0, 0, 1))[axis])
    disk(mat or steel, center, radius, radius*.55, axis, radius*.13, 16)
    disk(rubber, Vector(center) + v*(radius*.28), radius*.44, .005, axis, 0, 6)


def inset(mat, center, size, clip, bevel=.014):
    return box(mat, center, size, bevel, clip, 'y')


def side(mat, center, size, clip, bevel=.014):
    return box(mat, center, size, bevel, clip, 'x')


def grip(z, w, mat, trim):
    """Folding bail with articulated sockets on the lid."""
    for sign in BOTH:
        x = sign*w/2
        box(mat, (x, 0, z+.04), (.21, .5, .12), .032, .05)
        for y in (-.17, .17):
            fastener((x, y, z+.103), 'z', .032)
        disk(trim, (x, 0, z+.13), .096, .19, 'x')
        beam(mat, (x, 0, z+.12), (x*.81, 0, z+.3), .13, .15, .026)
    box(mat, (0, 0, z+.303), (w*.88, .18, .135), .036)
    box(rubber, (0, 0, z+.304), (w*.57, .205, .161), .039)
    for s in BOTH:
        box(trim, (s*w*.288, 0, z+.304), (.043, .209, .166), .016)


def torus(mat, center, radius, thickness, axis='z'):
    bpy.ops.mesh.primitive_torus_add(major_radius=radius, minor_radius=thickness,
                                    major_segments=72, minor_segments=16, location=center)
    obj = bpy.context.object
    if axis == 'x':
        obj.rotation_euler.y = pi/2
    if axis == 'y':
        obj.rotation_euler.x = pi/2
    obj.data.materials.append(mat)
    for face in obj.data.polygons:
        face.use_smooth = True
    return obj



def roman(rank, y, z, trim, light, enamel):
    # A stepped, clipped escutcheon with a luminous gasket.
    w = .71 + .295 * rank
    for mat, ofs, scale, depth, cut in (
            (iron, 0, .13, .18, .24), (trim, .099, .08, .08, .23),
            (rubber, .145, -.026, .046, .19), (light, .17, -.08, .038, .175),
            (enamel, .19, -.139, .04, .16)):
        inset(mat, (0, y-ofs, z), (w+scale, depth, 1.41+scale), cut, .017)
    # Flared serifs are part of the solid geometry, independent of system fonts.
    profile = [(-.174, -.463), (.174, -.463), (.174, -.382), (.082, -.33),
               (.082, .33), (.174, .382), (.174, .463), (-.174, .463),
               (-.174, .382), (-.082, .33), (-.082, -.33), (-.174, -.382)]
    for i in range(rank):
        x = (i - (rank-1)/2) * .388
        prism(trim, (x, y-.26, z), profile, .123, 'y', .021)


def mystic(rank):
    body_color, panel_color, seam_color, trim = (
        ('1b2c47', '395777', '0097ff', silver),
        ('0e383d', '116155', '00f887', material('Rose copper', 'ff9c5e', .8, .26)),
        ('321451', '67228e', 'b520ff', gold),
    )[rank-1]
    enamel = material('Enamel', body_color, .57, .29, coat=.28)
    panel = material('Armor', panel_color, .62, .31, coat=.27, grain=.12)
    light = material('Luminous resin', seam_color, .18, .25, glow=3.1)
    w, d = (3.45, 3.64, 3.91)[rank-1], (2.09, 2.19, 2.37)[rank-1]
    x, y = w/2, d/2
    seam = 1.41 + .095*rank
    z = seam + .55
    box(rubber, (0, 0, z/2), (w-.09, d-.09, z-.12), .075, .19)
    box(enamel, (0, 0, seam/2), (w, d, seam-.14), .064, .22)
    box(panel, (0, 0, .16), (w+.06, d+.06, .23), .036, .235)
    box(trim, (0, 0, .269), (w-.012, d-.012, .04), .012, .216)
    box(iron, (0, 0, seam-.137), (w+.08, d+.08, .154), .032, .235)
    box(light, (0, 0, seam), (w+.013, d+.013, .108), .021, .22)
    box(panel, (0, 0, seam+.29), (w+.08, d+.08, .46), .051, .225)
    box(trim, (0, 0, seam+.116), (w+.09, d+.09, .084), .021, .247)
    box(enamel, (0, 0, z-.017), (w-.17, d-.17, .14), .035, .21)
    box(iron, (0, 0, z+.04), (w-1.42, d-.42, .047), .015, .18)
    box(light, (0, 0, z+.067), (w-1.55, d-.56, .033), .009, .155)
    box(panel, (0, 0, z+.1), (w-1.64, d-.66, .067), .017, .14)
    grip(z+.124, 1.18, iron if rank == 1 else trim, trim)
    for s in BOTH:
        # External crash frame and stepped shoulder caps.
        sx = s*(x-.426)
        inset(iron, (sx, -y-.055, seam*.51), (.412, .152, seam-.055), .09, .034)
        inset(panel, (sx, -y-.146, seam*.5), (.31, .092, seam-.24), .066)
        inset(trim, (sx, -y-.203, seam*.51), (.18, .041, seam-.47), .055)
        inset(iron, (sx, -y-.224, seam*.57), (.073, .021, seam-.88), .029, .008)
        for h in (.255, seam- .27):
            fastener((sx, -y-.229, h), radius=.047, mat=trim)
        inset(trim, (sx, -y-.102, seam+.309), (.42, .242, .53), .076, .038)
        inset(iron, (sx, -y-.225, seam+.305), (.24, .034, .33), .046)
        for offset in range(rank):
            box(light, (sx, -y-.25, seam+.226+.074*offset), (.137, .018, .035), .006)
        box(trim, (sx, 0, z+.044), (.424, d+.17, .185), .039, .07)
        box(enamel, (sx, 0, z+.132), (.238, d-.12, .077), .015, .06)
        for t in BOTH:
            fastener((sx, t*(y-.173), z+.172), 'z', .046, trim)
        for h, thickness in ((.365, .059), (seam-.25, .059)):
            box(trim, (s*(x-.962), -y-.036, h), (.79, .062, thickness), .013)
        for i in range(3):
            inset(panel, (s*(x-.895), -y-.019, .548+i*.236),
                  (.67, .058, .15), .058)
        box(iron, (0, s*(y-.275), z+.058), (w-1.43, .14, .079), .021)
        for j in range(rank):
            inset(trim, (s*(x-.85-j*.119), -y-.064, seam+.31), (.069, .042, .239), .017)
    # Radiator with lit louvers behind the right-hand impact guards.
    mid = seam*.51
    side(iron, (x+.03, 0, mid), (.101, d-.72, .94), .138)
    side(rubber, (x+.095, 0, mid), (.05, d-.86, .78), .113)
    for j in range(4):
        h = mid-.25+j*.16
        side(light if j % 3 == 0 else panel, (x+.127, 0, h), (.046, d-1.09, .071), .028)
        box(steel if rank == 1 else trim, (x+.169, 0, h+.062), (.113, d-1, .073), .015)
    for s in BOTH:
        sy = s*(y-.29)
        side(trim, (x+.043, sy, mid), (.157, .182, seam-.28), .047, .027)
        side(enamel, (x+.135, sy, mid), (.055, .106, seam-.46), .042)
        fastener((x+.167, sy, .361), 'x', .042, trim)
        fastener((x+.167, sy, seam-.306), 'x', .042, trim)
    side(enamel, (x+.052, 0, seam+.333), (.06, d-.61, .19), .084)
    for s in BOTH:
        fastener((x+.085, s*(y-.46), seam+.333), 'x', .047, trim)
    roman(rank, -y-.134, seam-.35, trim, light, enamel)

    if rank == 2:
        # Split copper lid and twin illuminated side keys.
        for s in BOTH:
            for t in BOTH:
                bar = box(trim, (s*.52, t*.49, z+.159), (.663, .072, .057), .022)
                bar.rotation_euler.z = radians(16*s*t)
            side(trim, (x+.26, .248*s, mid), (.109, .147, 1.073), .065, .027)
            side(light, (x+.32, .248*s, mid), (.028, .055, .653), .019, .008)
            inset(trim, (s*(x-.914), -y-.084, .841), (.272, .062, .233), .096)
    if rank == 3:
        # Massive pierced crown, armoured feet and stepped shoulder plates.
        for s in BOTH:
            x0 = (x-.409)*s
            for t in BOTH:
                box(trim, (x0, t*(y-.173), .188), (.631, .691, .368), .041, .154)
                box(enamel, (x0, t*(y-.166), .08), (.508, .586, .168), .028, .105)
                box(trim, (x0, t*(y-.157), z+.126), (.631, .601, .32), .044, .103)
                box(panel, (x0, t*(y-.157), z+.298), (.457, .448, .093), .029, .104)
                disk(trim, (x0, t*(y-.157), z+.348), .165, .042, n=4)
                disk(light, (x0, t*(y-.157), z+.383), .099, .039, n=4)
            box(trim, (x0, 0, z+.177), (.271, d-.37, .168), .033, .057)
            box(panel, (x0, 0, z+.264), (.147, d-1.024, .053), .014, .039)
            side(trim, (x+.271, s*.55, mid), (.16, .197, 1.127), .076, .032)
            box(trim, (0, s*.686, z+.154), (1.849, .133, .116), .027, .041)
            box(light, (0, s*.564, z+.146), (1.746, .061, .044), .011, .024)
            for i in range(3):
                x1 = s*(.916+.064*i)
                block = inset(trim, (x1, -y-.077, .57+.23*i), (.284, .067, .071), .017)
                block.rotation_euler.y = radians(s*16)


def star(mat, center, radius, axis='y'):
    """Faceted metal stamping with ten alternating ridges."""
    r = [radius, radius*.456]*5
    contour = [(a*cos(pi/2 + i*pi/5), a*sin(pi/2 + i*pi/5)) for i, a in enumerate(r)]
    prism(mat, center, contour, .073, axis, .012)
    coords = [(u, -.036, v) for u, v in contour] + [(0, -.036-radius*.28, 0)]
    faces = [(i, (i+1) % 10, 10) for i in range(10)]
    if axis == 'z':
        coords = [(x, z, -y) for x, y, z in coords]
    return mesh(mat, coords, faces, center)


def tactical():
    paint = material('Marine paint', '00b6b7', .41, .32, grain=.1)
    muted = material('Gunmetal', '435967', .7, .315, grain=.22)
    yellow = material('Safety yellow', 'ffbd04', .4, .265, coat=.35)
    box(iron, (0, 0, 1), (3.98, 2.19, 1.91), .089, .17)
    box(muted, (0, 0, .836), (4.013, 2.225, 1.315), .05, .15)
    box(paint, (0, 0, .205), (4.123, 2.32, .251), .047, .205)
    box(steel, (0, 0, .108), (4.19, 2.372, .109), .022, .219)
    box(paint, (0, 0, 1.707), (4.1, 2.302, .448), .047, .146)
    box(rubber, (0, 0, 1.478), (4.141, 2.344, .082), .022, .169)
    box(yellow, (0, 0, 1.567), (4.157, 2.356, .104), .021, .177)
    box(steel, (0, 0, 1.952), (4.14, 2.345, .126), .038, .184)
    # Ribbed lid with a steel star and double raised rails.
    box(muted, (0, 0, 2.027), (3.71, 2.027, .073), .026, .175)
    for s in BOTH:
        box(paint, (0, s*.832, 2.101), (3.6, .218, .156), .03, .097)
        for t in BOTH:
            y = s*.34
            box(iron, (t*1.03, y, 2.08), (.824, .461, .092), .027, .093)
            for i in range(4):
                rib = box(steel, (t*(.736+.192*i), y, 2.14), (.106, .353, .095), .02, .035)
                rib.rotation_euler.z = radians(-23*t)
    disk(iron, (0, 0, 2.093), .721, .071, n=8, phase=pi/8)
    disk(paint, (0, 0, 2.136), .615, .059, n=8, phase=pi/8)
    star(silver, (0, 0, 2.188), .536, 'z')
    # Recessed front, chevron fluting and an embossed star.
    inset(iron, (0, -1.133, .922), (1.735, .132, 1.37), .208, .032)
    inset(steel, (0, -1.21, .922), (1.644, .055, 1.281), .207)
    inset(paint, (0, -1.244, .922), (1.531, .055, 1.163), .167)
    star(yellow, (0, -1.302, .908), .61)
    for s in BOTH:
        for v in BOTH:
            fastener((s*.639, -1.277, .922+v*.31), radius=.047, mat=iron)
        # Recessed flip latches with bright safety toggles.
        x = s*1.204
        inset(iron, (x, -1.189, 1.06), (.596, .208, 1.886), .073, .042)
        inset(steel, (x, -1.287, 1.095), (.435, .11, 1.578), .067, .029)
        inset(rubber, (x, -1.346, 1.097), (.292, .052, 1.274), .058)
        for z in (.506, 1.748):
            disk(iron, (x, -1.38, z), .079, .495, 'x')
            disk(silver, (x, -1.38, z), .052, .546, 'x')
        inset(yellow, (x, -1.376, 1.279), (.474, .143, .787), .077, .026)
        inset(iron, (x, -1.452, 1.291), (.288, .039, .331), .045)
        box(silver, (x, -1.49, 1.275), (.154, .09, .218), .021)
        for t in BOTH:
            box(yellow, (x+.166*t, -1.416, .787), (.072, .076, .279), .015)
        disk(yellow, (x, -1.416, .651), .058, .391, 'x')
        for t in BOTH:
            box(steel, (x, t*.836, 2.135), (.458, .465, .165), .033, .063)
            fastener((x, t*.827, 2.227), 'z', .057, iron)
            # Clipped steel bumpers protect the corners.
            box(steel, (s*1.87, t*.971, .841), (.352, .359, 1.44), .038, .132)
            for h in (.29, 1.802):
                box(iron, (s*1.857, t*.978, h), (.476, .487, .46), .051, .114)
                if t < 0:
                    fastener((s*1.796, -1.226, h))
                if s > 0:
                    fastener((2.104, t*.921, h), 'x')
        inset(paint, (s*1.743, -1.174, .987), (.242, .1, .87), .062)
    side(iron, (2.038, 0, .875), (.125, 1.49, .942), .125)
    for i in range(5):
        bar = side(paint, (2.118, .249*(i-2), .89), (.112, .135, .593), .057)
        bar.rotation_euler.x = radians(-15)
    for t in BOTH:
        side(yellow, (2.207, t*.673, 1.004), (.311, .204, .426), .051, .036)
    disk(iron, (2.313, 0, 1.042), .082, 1.467, 'y')
    disk(rubber, (2.313, 0, 1.042), .108, .896, 'y')



def mega():
    red = material('Lacquered red', 'be151c', .47, .28, coat=.46, grain=.05)
    ruby = material('Scarlet inset', 'f1311b', .47, .27, coat=.51)
    wine = material('Oxblood', '55151e', .62, .31)
    gild = material('Pale gold', 'ffcf62', .8, .22)
    # Vaulted lid, its armor bands and end caps share the same elliptic arch.
    def arch(mat, x, width, outset, bevel):
        contour = [(-1.16-outset, -.18), (1.16+outset, -.18)]
        contour.extend(((1.16+outset)*cos(pi*i/40), (.856+outset)*sin(pi*i/40)) for i in range(41))
        return prism(mat, (x, 0, 1.82), contour, width, 'x', bevel)

    box(wine, (0, 0, .875), (3.98, 2.273, 1.563), .088, .139)
    box(red, (0, 0, .83), (4.064, 2.322, 1.377), .058, .143)
    box(brass, (0, 0, .208), (4.178, 2.431, .252), .045, .161)
    box(gold, (0, 0, .288), (4.224, 2.463, .123), .022, .164)
    box(iron, (0, 0, 1.572), (4.128, 2.398, .137), .036, .168)
    arch(red, 0, 4.052, 0, .036)
    for h in (1.44, 1.717):
        box(gold, (0, 0, h), (4.254, 2.535, .172), .037, .106)
    for s in BOTH:
        # Cut-out side panels and gilt borders.
        side(wine, (s*2.027, 0, .891), (.125, 1.924, 1.044), .16, .036)
        side(gold, (s*2.099, 0, .891), (.065, 1.81, .924), .181)
        side(red, (s*2.138, 0, .891), (.071, 1.683, .787), .157)
        for t in BOTH:
            x, y = s*1.873, t*1.064
            box(brass, (x, y, .812), (.353, .34, 1.565), .057, .082)
            for h in (.287, 1.421):
                box(gold, (x, y, h), (.476, .487, .362), .055, .106)
                if s > 0:
                    fastener((2.118, y, h), 'x', .072, brass)
            box(iron, (x, y, .094), (.441, .48, .189), .028, .082)
        arch(gold, s*1.944, .236, .097, .034)
        arch(gild, s*1.846, .068, .117, .014)
        arch(wine, s*2.073, .082, -.077, .026)
        arch(ruby, s*2.118, .063, -.163, .023)
        # Double straps flank each armored rib.
        x = s*1.175
        arch(wine, x, .583, .066, .027)
        arch(brass, x, .476, .103, .023)
        for t in BOTH:
            arch(gold, x+t*.199, .113, .145, .025)
        for a in range(0, 181, 30):
            angle = radians(a)
            stud = disk(gild, (x, 1.267*cos(angle), 1.82+.965*sin(angle)), .075, .084, bevel=.016, n=8)
            stud.rotation_euler.x = angle - pi/2
        inset(wine, (x, -1.213, .93), (.587, .232, 1.589), .071, .035)
        inset(brass, (x, -1.334, .913), (.477, .12, 1.545), .072, .023)
        for t in BOTH:
            inset(gold, (x+t*.188, -1.378, .934), (.102, .127, 1.537), .041, .023)
        for h in (.295, .881, 1.458):
            inset(gold, (x, -1.422, h), (.57, .146, .291), .077, .027)
            disk(gild, (x, -1.517, h), .084, .073, 'y', .014, 8)
        arch(gold, s*.644, .071, .019, .012)
        for h in (.55, .845, 1.139):
            inset(ruby, (s*.741, -1.156, h), (.55, .079, .192), .053)
    # Carrying hoop and the deep sculpted keyway of the main lock.
    disk(brass, (2.172, 0, 1.046), .308, .139, 'x', .037, 8, pi/8)
    disk(gold, (2.254, 0, 1.046), .193, .142, 'x', .036)
    torus(gold, (2.312, 0, .791), .29, .065, 'x')
    for s in BOTH:
        box(brass, (s*.355, -1.251, 1.783), (.168, .225, .659), .044)
    disk(gold, (0, -1.229, 2.085), .1, .871, 'x')
    inset(wine, (0, -1.267, 1.325), (1.331, .258, 1.318), .267, .026)
    inset(gold, (0, -1.43, 1.325), (1.261, .293, 1.251), .244, .061)
    inset(brass, (0, -1.566, 1.325), (1.033, .101, 1.032), .21, .023)
    inset(gild, (0, -1.612, 1.325), (.962, .086, .964), .196, .032)
    disk(rubber, (0, -1.656, 1.447), .18, .026, 'y')
    prism(rubber, (0, -1.657, 1.217), [(-.166, -.217), (.166, -.217), (.061, .165), (-.061, .165)],
          .031, 'y', .008)



def timber(axis, offset):
    """Long fibers and chips in olive paint, wearing through at board edges."""
    mat = material('Weathered pine', '756e42', .035, .66, coat=0)
    nodes = mat.node_tree.nodes
    link = mat.node_tree.links.new
    surface = nodes['Principled BSDF']
    surface.inputs['Specular IOR Level'].default_value = .255
    coords = nodes.new('ShaderNodeTexCoord').outputs['Object']
    vector = nodes.new('ShaderNodeVectorMath')
    vector.operation = 'MULTIPLY'
    vector.inputs[1].default_value = tuple(1 if axis == k else 16 for k in 'xyz')
    link(coords, vector.inputs[0])
    fibers = nodes.new('ShaderNodeTexNoise')
    fibers.inputs['Scale'].default_value = 2.7
    fibers.inputs['Roughness'].default_value = .61
    fibers.inputs['Detail'].default_value = 5
    link(vector.outputs[0], fibers.inputs['Vector'])
    chips = nodes.new('ShaderNodeTexNoise')
    chips.inputs['Scale'].default_value = 9+offset
    chips.inputs['Detail'].default_value = 5
    link(coords, chips.inputs['Vector'])
    score = nodes.new('ShaderNodeMath')
    score.operation = 'MULTIPLY_ADD'
    score.inputs[1].default_value = .55
    link(chips.outputs['Fac'], score.inputs[0])
    link(fibers.outputs['Fac'], score.inputs[2])
    edges = nodes.new('ShaderNodeMath')
    edges.operation = 'MULTIPLY_ADD'
    edges.inputs[1].default_value = 1.52
    link(nodes.new('ShaderNodeNewGeometry').outputs['Pointiness'], edges.inputs[0])
    link(score.outputs[0], edges.inputs[2])
    shift = nodes.new('ShaderNodeMath')
    shift.operation = 'SUBTRACT'
    shift.inputs[1].default_value = 1.014 + .016*offset
    link(edges.outputs[0], shift.inputs[0])
    ramp = nodes.new('ShaderNodeValToRGB')
    colors = ramp.color_ramp.elements
    colors[0].color = rgb('212412')
    colors[1].color = rgb('f3c383')
    for pos, value in ((.32, '394022'), (.52, '515d31'), (.65, '798145'),
                       (.678, 'a09b63'), (.686, '7e4824'), (.775, 'cd8c46')):
        colors.new(pos).color = rgb(value)
    link(shift.outputs[0], ramp.inputs[0])
    link(ramp.outputs[0], surface.inputs['Base Color'])
    bump = nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = .56
    bump.inputs['Distance'].default_value = .031
    link(ramp.outputs[0], bump.inputs['Height'])
    link(bump.outputs[0], surface.inputs['Normal'])
    return mat


def old_school():
    wood = [timber('x', i) for i in range(3)]
    post = timber('z', 1)
    cross = timber('y', 0)
    band = material('Blackened steel', '53524c', .77, .44, grain=.36)
    rivet = material('Galvanized hardware', 'a49e8c', .76, .35, grain=.15)
    ink = material('Stencil', 'd4c896', 0, .74, coat=0)
    box(rubber, (0, 0, .981), (3.93, 1.928, 1.724), .025)
    for i in range(5):
        box(wood[(i+1) % 3], (0, (i-2)*.415, 1.891), (3.929, .407, .216), .024)
    for s in BOTH:
        for i in range(4):
            h = .327+.431*i
            box(wood[i % 3], (0, s*1.056, h), (4.013, .164, .42), .018)
            box(cross, (s*2.081, 0, h), (.167, 2.274, .42), .018)
        for t in BOTH:
            x, y = s*1.561, t*1.178
            box(post, (x, y, .957), (.335, .176, 1.73), .026)
            for h in (.245, 1.726):
                box(band, (x, y, h), (.37, .246, .316), .038)
                if t < 0:
                    fastener((x, -1.31, h), radius=.069, mat=rivet)
            # Angle iron guards, with paired carriage bolts.
            for h in (.295, 1.817):
                box(band, (s*1.976, t*1.154, h), (.561, .103, .468), .021)
                box(band, (s*2.193, t*.931, h), (.101, .51, .467), .022)
                if t < 0:
                    for z in (h-.102, h+.102):
                        fastener((s*2.024, -1.211, z), radius=.044, mat=rivet)
                if s > 0:
                    fastener((2.25, t*.866, h), 'x', .055, rivet)
        box(cross, (s*1.566, 0, 2.053), (.336, 2.451, .18), .02)
        for x in (s*1.563, s*2.044):
            box(band, (x, 0, 2.142 if abs(x) < 1.8 else 2.01),
                (.109 if abs(x) < 1.8 else .252, 2.296, .064), .017)
            for t in BOTH:
                fastener((x, t*.992, 2.174 if abs(x) < 1.8 else 2.047), 'z', .046, rivet)
        box(wood[0], (0, s*1.153, .191), (3.82, .145, .249), .02)
        box(wood[1], (0, s*1.137, 1.886), (3.88, .159, .25), .024)
        box(band, (0, s*1.179, 1.642), (3.965, .096, .048), .009)
        # Webbing straps, inset clasps and front pull handle.
        x = s*1.052
        box(band, (x, 0, 2.002), (.221, 2.415, .069), .015)
        box(band, (x, -1.179, 1.154), (.217, .093, 1.734), .012)
        box(band, (x, -1.207, 1.685), (.266, .107, .61), .024)
        inset(rivet, (x, -1.271, 1.511), (.331, .085, .554), .073)
        for h in (1.304, 1.73):
            disk(band, (x, -1.341, h), .061, .343, 'x')
        inset(band, (x, -1.354, 1.522), (.171, .057, .284), .027)
        fastener((x, -1.39, 1.494), radius=.046, mat=brass)
        for h in (.424, .967):
            fastener((x, -1.234, h), radius=.047, mat=rivet)
        inset(band, (.434*s, -1.178, 1.126), (.279, .116, .437), .068)
        disk(rivet, (.434*s, -1.271, 1.075), .071, .292, 'x')
        beam(band, (.458*s, -1.292, 1.058), (.493*s, -1.372, .735), .101)
        # Cast end handles.
        side(band, (2.189, .53*s, 1.097), (.133, .277, .47), .06)
        beam(band, (2.218, .53*s, 1.158), (2.406, .533*s, .977), .126)
    disk(band, (0, -1.372, .735), .077, 1.072, 'x')
    disk(rivet, (2.391, 0, .981), .088, 1.202, 'y')
    # Stencilled "this way up" marks on the two middle lid boards.
    for s in BOTH:
        prism(ink, (s*.242, 0, 2.001), [(-.079, -.353), (.079, -.353), (.079, .079),
               (.192, .079), (0, .354), (-.192, .079), (-.079, .079)], .008, bevel=.002)
    box(ink, (0, -.449, 2.001), (.921, .078, .008), .003)



def vault_badge(level, trim, light, enamel):
    """Milled rank plate with raised strokes. No system font or decals."""
    digits = ('', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X')[level]
    widths = {'I': .25, 'V': .58, 'X': .6}
    size = sum(widths[d] for d in digits) + .09 * (len(digits)-1)
    span = max(1.23, size+.56)
    for mat, y, depth, cut, margin in ((iron, 1.47, .24, .24, .18), (trim, 1.6, .11, .215, .09),
                                       (enamel, 1.675, .09, .18, 0.)):
        inset(mat, (0, -y, 1.14), (span+margin, depth, 1.13+margin), cut, .023)
    x = -size/2
    for digit in digits:
        width = widths[digit]
        center = x + width/2
        if digit == 'I':
            inset(trim, (center, -1.771, 1.14), (.14, .114, .74), .024)
            for sign in BOTH:
                inset(trim, (center, -1.771, 1.14+sign*.356), (.25, .115, .085), .021)
        else:
            for sign in BOTH:
                stroke = inset(trim, (center+(sign*.118 if digit == 'V' else 0), -1.77, 1.14),
                               (.15, .12, .845 if digit == 'V' else .89), .025)
                stroke.rotation_euler.y = sign * radians(17 if digit == 'V' else 30)
        x += width+.09
    for sign in BOTH:
        inset(light, (sign*(span/2-.121), -1.733, 1.14), (.046, .044, .415), .02, .009)


def black_box(level=1):
    coal = material('Graphite', '191c23', .4, .49, coat=.045, grain=.12)
    edge = material('Black chrome', '363942', .92, .215, coat=.31)
    lid = material('Onyx', '23262d', .6, .35, coat=.085, grain=.09)
    black = material('Carbon', '090b11', .56, .28, coat=.1)
    color = ('ff6906', '56ceff', '18f3bd', '3671ff', 'bb55ff', 'ff3389', 'ff2834',
             'ff691b', 'ffce27', 'fff5b4')[level-1]
    amber = material('Seam optics', color, .16, .26, glow=4.8)
    champagne = material('Champagne gold', 'ffcd58', .86, .203, coat=.23)
    if level >= 2:
        edge = material('Anodised rim', color, .85, .27, coat=.22)
    # A low, deeply clipped body with inset armor and a floating upper shell.
    box(black, (0, 0, 1.029), (3.915, 2.384, 1.94), .112, .419)
    box(coal, (0, 0, .683), (4.031, 2.495, 1.097), .061, .428)
    box(edge, (0, 0, .189), (4.123, 2.578, .216), .04, .481)
    box(black, (0, 0, 1.188), (4.118, 2.555, .173), .026, .463)
    box(amber, (0, 0, 1.306), (4.029, 2.49, .049), .012, .426)
    box(edge, (0, 0, 1.43), (4.136, 2.56, .198), .032, .47)
    box(coal, (0, 0, 1.701), (4.049, 2.519, .427), .06, .429)
    box(edge, (0, 0, 1.918), (3.889, 2.316, .101), .023, .368)
    box(black, (0, 0, 1.986), (3.699, 2.149, .115), .034, .367)
    for s in BOTH:
        # Mirrored, overlapping strike plates with shadow gaps between them.
        def armor(mat, z, thickness, points, axis='z', bevel=.023):
            outline = [(s*u, v) for u, v in points[::s]]
            return prism(mat, (0, 0, z) if axis == 'z' else (0, z, 0),
                         outline, thickness, axis, bevel)

        armor(lid, 2.061, .127, [(.376, -.961), (1.312, -.961), (1.667, -.602),
              (1.667, .601), (1.308, .965), (.376, .965)])
        armor(coal, 2.138, .106, [(.384, -.781), (.904, -.781), (1.231, -.423),
              (1.231, .429), (.899, .78), (.384, .78)])
        armor(edge, 2.16, .105, [(1.076, -.78), (1.269, -.78), (1.567, -.45),
              (1.567, .459), (1.283, .78), (1.087, .78), (1.373, .423), (1.373, -.435)])
        box(amber, (s*.52, 0, 2.186), (.041, 1.355, .023), .009)
        for t in BOTH:
            fastener((s*.756, t*.581, 2.191), 'z', .046, iron)
            bumper = box(edge, (s*1.841, t*1.077, .74), (.58, .159, 1.046), .039, .107, 'y')
            bumper.rotation_euler.z = -s*t*pi/4
            guard = box(lid, (s*1.898, t*1.134, .755), (.358, .069, .715), .022, .077, 'y')
            guard.rotation_euler.z = -s*t*pi/4
            cap = box(edge, (s*1.827, t*1.057, 1.636), (.646, .192, .524), .046, .111, 'y')
            cap.rotation_euler.z = -s*t*pi/4
        armor(black, -1.253, .118, [(.312, .214), (1.331, .214), (1.553, .464),
              (1.553, .938), (1.433, 1.123), (.312, 1.123)], 'y')
        armor(coal, -1.332, .113, [(.333, .323), (.941, .323), (1.311, .994),
              (1.193, 1.064), (.333, 1.064)], 'y')
        armor(edge, -1.368, .11, [(1.022, .306), (1.302, .306), (1.566, .735),
              (1.566, 1.064), (1.429, 1.064)], 'y')
        armor(lid, -1.292, .124, [(.345, 1.493), (1.306, 1.493), (1.567, 1.832),
              (.345, 1.832)], 'y')
        for h in (.442, 1.646):
            fastener((s*.771, -1.398 if h < 1 else -1.36, h), radius=.039, mat=iron)
        # Recessed gold elements of the encircling lock.
        box(black, (s*.376, 0, 2.042), (.103, 2.397, .177), .023)
        inset(black, (s*.376, -1.324, 1.092), (.093, .219, 1.904), .044)
        inset(amber, (s*.386, -1.441, .788), (.033, .02, .588), .013, .006)
    side(black, (2.051, 0, .687), (.139, 1.478, .845), .164)
    side(edge, (2.124, 0, .687), (.082, 1.329, .715), .144)
    side(coal, (2.178, 0, .687), (.061, 1.218, .602), .115)
    for i in range(-2, 3):
        v = side(black, (2.207, i*.192, .69), (.051, .112, .413), .049)
        v.rotation_euler.x = -.338
    side(black, (2.036, 0, 1.685), (.106, 1.428, .208), .085)
    for i in range(3):
        side(amber, (2.095, (i-1)*.243, 1.686), (.034, .174, .061), .019, .01)
    # A single bright gold band folds across the entire lid into the buckle.
    strap = [(-1.419, .159), (-1.247, .159), (-1.247, 1.842),
             (-1.014, 2.041), (1.232, 2.041), (1.232, 2.183),
             (-1.071, 2.183), (-1.419, 1.903)]
    prism(gold, (0, 0, 0), strap, .653, 'x', .039)
    box(champagne, (0, .025, 2.185), (.433, 2.091, .037), .014, .082)
    if level == 1:
        inset(iron, (0, -1.454, 1.205), (1.103, .203, .799), .223, .034)
        inset(champagne, (0, -1.537, 1.205), (1.019, .145, .727), .191, .035)
        inset(black, (0, -1.608, 1.205), (.847, .089, .542), .142, .025)
        inset(edge, (0, -1.657, 1.205), (.633, .039, .272), .118)
        inset(amber, (0, -1.688, 1.205), (.429, .034, .076), .03, .009)
    else:
        vault_badge(level, champagne, amber, black)
    for h in (.531, 1.73):
        for s in BOTH:
            fastener((s*.195, -1.427, h), radius=.039, mat=brass)



def glass():
    # Keep the miniature legible at 200 px. The Fresnel term increases the
    # reflection/transmission mix towards the rim of the thin glass shell.
    mat = material('Crystal', 'acdfff', .12, .114, coat=.65)
    tree = mat.node_tree
    link = tree.links.new
    surface = tree.nodes['Principled BSDF']
    surface.inputs['Transmission Weight'].default_value = .29
    surface.inputs['IOR'].default_value = 1.46
    edge = tree.nodes.new('ShaderNodeFresnel')
    edge.inputs['IOR'].default_value = 1.47
    weight = tree.nodes.new('ShaderNodeMath')
    weight.operation = 'MULTIPLY_ADD'
    weight.inputs[1].default_value = 2.13
    weight.inputs[2].default_value = .042
    weight.use_clamp = True
    link(edge.outputs[0], weight.inputs[0])
    mix = tree.nodes.new('ShaderNodeMixShader')
    front = tree.nodes.new('ShaderNodeMath')
    front.operation = 'SUBTRACT'
    front.use_clamp = True
    link(weight.outputs[0], front.inputs[0])
    link(tree.nodes.new('ShaderNodeNewGeometry').outputs['Backfacing'], front.inputs[1])
    link(front.outputs[0], mix.inputs[0])
    link(tree.nodes.new('ShaderNodeBsdfTransparent').outputs[0], mix.inputs[1])
    link(surface.outputs[0], mix.inputs[2])
    link(mix.outputs[0], tree.nodes['Material Output'].inputs['Surface'])
    return mat


def sphere(mat, center, size):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=96, ring_count=64, location=center)
    obj = bpy.context.object
    obj.scale = size
    obj.data.materials.append(mat)
    for poly in obj.data.polygons:
        poly.use_smooth = True
    return obj


def miniature(blue, ice):
    """Stylized miniature on a local chassis frame, barrel pointing left."""
    pivot = bpy.data.objects.new('Miniature', None)
    bpy.context.collection.objects.link(pivot)
    parts = set(bpy.context.scene.objects)
    tread = material('Rubber treads', '101928', .15, .41)
    hull = material('Arctic blue', '075793', .49, .274, coat=.35)
    for s in BOTH:
        y = s*.429
        inset(tread, (0, y, .197), (1.927, .293, .49), .172, .043)
        inset(iron, (0, s*.577, .202), (1.749, .033, .379), .131, .012)
        for j in range(5):
            x = (j-2)*.338
            disk(steel, (x, s*.601, .201), .152, .068, 'y', .014, 24)
            disk(blue, (x, s*.644, .201), .109, .034, 'y', .009, 24)
            disk(gold, (x, s*.671, .201), .055, .029, 'y', .009, 10)
        for j in range(8):
            box(iron, ((j-3.5)*.177, y, -.032), (.146, .327, .066), .014)
        for t in BOTH:
            for j in range(3):
                part = box(steel, (t*(.813+.056*j), y, .048+.064*j), (.075, .327, .069), .011)
                part.rotation_euler.y = -t*.778
        box(hull, (0, s*.504, .469), (2.095, .429, .126), .041, .1)
        box(gold, (0, s*.695, .46), (1.736, .047, .058), .014)
    prism(hull, (0, 0, 0), [(-.981, .283), (.935, .283), (.967, .529),
          (.811, .716), (-.704, .716), (-1.112, .469)], 1.038, 'y', .053)
    box(blue, (.03, 0, .689), (1.555, 1.091, .114), .034, .131)
    for s in BOTH:
        disk(gold, (-.998, s*.352, .578), .087, .108, 'x')
        disk(ice, (-1.061, s*.352, .578), .063, .034, 'x')
    disk(iron, (0, 0, .742), .487, .115)
    box(hull, (.073, 0, .951), (1.067, .961, .455), .118, .177)
    box(gold, (.073, 0, .906), (1.091, .983, .081), .025, .201)
    box(blue, (.069, 0, 1.147), (.883, .829, .179), .064, .147)
    disk(steel, (.239, .051, 1.254), .242, .098)
    disk(hull, (.239, .051, 1.31), .189, .058)
    disk(gold, (.239, .051, 1.343), .14, .032)
    box(iron, (-.447, 0, .983), (.331, .519, .352), .092)
    # A short, elevated barrel with a brass muzzle ring and a dark bore.
    def at(x):
        return x, 0, .949 - .181*x

    for start, end, size, mat in ((-.48, -.82, .264, hull), (-.804, -1.667, .177, blue),
                                   (-1.465, -1.643, .251, gold), (-1.633, -1.722, .241, iron),
                                   (-1.711, -1.729, .14, rubber)):
        beam(mat, at(start), at(end), size)
    for part in set(bpy.context.scene.objects) - parts:
        part.parent = pivot
    pivot.rotation_euler.z = radians(53)
    pivot.scale = (.985, .985, .985)
    pivot.location = (.226, .012, 1.223)


def snowfall(ice):
    rng = random.Random(3007)
    vertices = []
    faces = []
    for _ in range(220):
        x, y, z = (rng.uniform(-1.6, 1.6) for _ in range(3))
        if x*x+y*y+z*z > 1.645**2 or z < -.81:
            continue
        r = rng.uniform(.014, .039)
        i = len(vertices)
        vertices.extend((x+u*r, y+v*r, 2.071+z+w*r) for u, v, w in
                        ((1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0), (0, 0, -1), (0, 0, 1)))
        for j in range(4):
            k = (j+1) % 4
            faces.extend(((i+j, i+k, i+5), (i+k, i+j, i+4)))
    mesh(ice, vertices, faces)


def fir_tree(x, y, size, snow, fir):
    for j in range(3):
        for mat, dz in ((fir, 0), (snow, .09)):
            bpy.ops.mesh.primitive_cone_add(
                vertices=10, radius1=size*(.246-.054*j-.351*dz), radius2=.016, depth=.516*size,
                location=(x, y, 1.365+(.255*j+dz)*size))
            bpy.context.object.data.materials.append(mat)


def snow_globe():
    snow = material('Snow', 'e2f6ff', .02, .72, coat=.04, grain=.36)
    fir = material('Fir', '075567', .12, .48)
    ice = material('Frost', '90eaff', .11, .26, glow=2.86)
    blue = material('Cobalt enamel', '0a2b74', .59, .25, coat=.55)
    for mat, z, radius, depth, bevel in (
            (iron, .073, 1.409, .139, .04), (gold, .159, 1.537, .161, .057),
            (blue, .269, 1.479, .134, .04), (ice, .35, 1.443, .045, .014),
            (gold, .422, 1.407, .102, .028), (blue, .613, 1.337, .392, .04),
            (gold, .817, 1.407, .096, .024), (blue, .895, 1.47, .114, .023),
            (gold, .956, 1.503, .052, .017), (ice, .999, 1.468, .048, .014)):
        disk(mat, (0, 0, z), radius, depth, bevel=bevel, n=96)
    for j in range(24):
        angle = j*pi/12
        pos = Vector((sin(angle), -cos(angle), 0))*1.349 + Vector((0, 0, .617))
        if j % 3 == 2:
            gem = disk(gold, pos, .167, .067, 'y', .014, 4)
            gem.rotation_euler.z = angle
            center = disk(ice, (pos.x*1.03, pos.y*1.03, .617), .093, .045, 'y', .01, 4)
            center.rotation_euler.z = angle
        else:
            pin = disk(gold, pos, .047, .057, 'y')
            pin.rotation_euler.z = angle
    torus(gold, (0, 0, 1.021), 1.396, .053)
    sphere(snow, (0, 0, 1.045), (1.376, 1.376, .232))
    sphere(snow, (-.525, .515, 1.193), (.671, .585, .231))
    for x, y, h in ((-.918, .377, 1.55), (-.593, .94, 1.225), (-1.193, -.013, 1.019)):
        fir_tree(x, y, h, snow, fir)
    miniature(blue, ice)
    snowfall(ice)
    shell = sphere(glass(), (0, 0, 2.071), (1.728,)*3)
    shell.visible_shadow = False
    shell.visible_diffuse = False
    shell.visible_glossy = False
    shell.visible_transmission = False



def daily(rank):
    """Three sizes of the same ribbed dispatch case. No external bitmaps."""
    paint = material('Enamel', ('909da8', '145ca8', '512788')[rank], .55, .28, grain=.13)
    dark = material('Recesses', ('344052', '11234b', '2b143a')[rank], .62, .32)
    trim, edge = ((steel, silver), (silver, silver), (gold, gold))[rank]
    h = .95 + rank*.18
    z = h + .14
    box(iron, (0, 0, .13), (3.02, 1.94, .19), .04, .18)
    box(paint, (0, 0, .14+h/2), (2.94, 1.88, h), .055, .15)
    box(rubber, (0, 0, z+.04), (3, 1.92, .12), .012, .16)
    box(trim, (0, 0, z+.14), (3.06, 1.97, .15), .027, .17)
    box(paint, (0, 0, z+.29), (3.02, 1.94, .26), .057, .18)
    top = z+.42
    box(dark, (0, 0, top), (1.45, 1.52, .035), .01, .15)
    box(paint, (0, 0, top+.03), (1.36, 1.43, .06), .018, .14)
    grip(top+.06, .94, iron, edge)
    inset(dark, (0, -.94, .14+h*.5), (1.4, .06, h-.28), .10)
    inset(paint, (0, -.977, .14+h*.5), (1.31, .035, h-.37), .09)
    for i in range(rank+1):
        x = (i-rank*.5)*.24
        beam(edge, (x-.087, -1.01, .14+h*.5-.16),
             (x+.087, -1.01, .14+h*.5+.16), .105, .055)
    for sign in BOTH:
        x = sign*.98
        box(trim, (x, 0, top), (.25, 1.97, .105), .026, .046)
        for y in (-.77, .77):
            fastener((x, y, top+.057), 'z', .046, iron)
        inset(iron, (x, -.965, .14+h*.5), (.29, .10, h-.03), .035)
        inset(trim, (x, -1.012, z-.04), (.33, .115, .63), .05)
        inset(dark, (x, -1.073, z-.04), (.225, .03, .44), .03)
        disk(edge, (x, -1.07, z+.135), .07, .346, 'x')
        inset(edge, (x, -1.102, z-.047), (.137, .085, .345), .023)
        fastener((x, -1.15, z-.14), mat=iron)
        fastener((x, -1.025, .32), mat=edge)
        side(dark, (1.465, sign*.61, .14+h*.5), (.08, .235, h-.17), .045)
        side(trim, (1.53, sign*.61, .14+h*.5), (.087, .162, h-.25), .055)
        for side_y in (-.77, .77):
            box(trim, (sign*1.35, side_y, .20), (.38, .44, .36), .035, .12)
        if rank:
            box(trim, (sign*1.325, 0, top-.013), (.12, 1.82, .104), .014, .03)
    side(iron, (1.47, 0, z-.352), (.112, .88, .40), .09)
    for y in (-.31, .31):
        disk(edge, (1.57, y, z-.32), .09, .18, 'x')
        beam(trim, (1.65, y, z-.32), (1.65, y, z-.56), .085)
    disk(steel, (1.65, 0, z-.56), .048, .70, 'y')
    disk(rubber, (1.65, 0, z-.56), .068, .48, 'y')


MODELS = {
    80: lambda: daily(0),
    81: lambda: daily(1),
    82: lambda: daily(2),
    3001: lambda: mystic(1),
    3008: lambda: mystic(2),
    3002: lambda: mystic(3),
    3003: tactical,
    3004: mega,
    3005: old_school,
    3006: black_box,
    3007: snow_globe,
    # Earned Black Boxes use their storage identifiers, without a market SKU.
    **{ident: (lambda n=rank: black_box(n))
       for rank, ident in enumerate((10403, 6670, 6669, 6668, 6667, 6666, 6665, 6664, 6663), 2)},
}


def studio(scene, size, samples):
    # Identical orthographic projection and frame margins for all SKUs.
    camera = bpy.data.cameras.new('Product camera')
    camera.type = 'ORTHO'
    cam = bpy.data.objects.new(camera.name, camera)
    scene.collection.objects.link(cam)
    scene.camera = cam
    position = Vector((5.5, -8.5, 4.65))
    rotation = position.to_track_quat('Z', 'Y')
    cam.rotation_euler = rotation.to_euler()
    bpy.context.view_layer.update()
    coords = []
    for obj in scene.objects:
        if obj.type == 'MESH':
            view = rotation.inverted().to_matrix().to_4x4() @ obj.matrix_world
            coords.extend(view @ vertex.co for vertex in obj.data.vertices)
    low = Vector(map(min, zip(*coords)))
    high = Vector(map(max, zip(*coords)))
    target = rotation @ ((high+low)*.5)
    cam.location = target + position
    camera.ortho_scale = max((high-low).xy)/.928

    scene.world = bpy.data.worlds.new('Cyclorama')
    bg = scene.world.node_tree.nodes['Background']
    bg.inputs['Color'].default_value = rgb('adbddb')
    bg.inputs['Strength'].default_value = .58
    for name, pos, color, watts, w, h in (
            ('Key', (-3, -4.5, 6), 'fff1dc', 625, 4.3, 3.2),
            ('Fill', (5, -2, 2.5), 'd5e4ff', 217, 2, 5),
            ('Strip', (1.8, 3.5, 4), 'd5e8ff', 750, 4, .9),
            ('Bounce', (-4, -2, -.8), 'ffe1d2', 146, 2.2, 2),
            ('Hair', (-3.5, 2, 2), 'ecf6ff', 383, 1.5, 3.5)):
        light = bpy.data.lights.new(name, 'AREA')
        light.energy = watts
        light.color = rgb(color)[:3]
        light.shape = 'RECTANGLE'
        light.size = w
        light.size_y = h
        lamp = bpy.data.objects.new(name, light)
        scene.collection.objects.link(lamp)
        lamp.location = target + Vector(pos)
        lamp.rotation_euler = (target - lamp.location).to_track_quat('-Z', 'Y').to_euler()

    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = samples
    scene.cycles.seed = 13
    scene.cycles.max_bounces = 6
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = 'OPENIMAGEDENOISE'
    scene.render.film_transparent = True
    scene.render.resolution_percentage = 100
    scene.render.resolution_x = size
    scene.render.resolution_y = size
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Medium High Contrast'
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.image_settings.color_depth = '8'
    scene.render.image_settings.compression = 100
    scene.render.use_stamp = False
    scene.render.dither_intensity = 0
    # Bloom comes only from the light strips, never from polished metal.
    scene.view_layers[0].use_pass_emit = True
    tree = bpy.data.node_groups.new('Edge light', 'CompositorNodeTree')
    scene.compositing_node_group = tree
    tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    output = tree.nodes.new('NodeGroupOutput')
    render = tree.nodes.new('CompositorNodeRLayers')
    render.scene = scene
    fog = tree.nodes.new('CompositorNodeGlare')
    fog.inputs['Type'].default_value = 'Fog Glow'
    fog.inputs['Quality'].default_value = 'High'
    fog.inputs['Threshold'].default_value = .04
    fog.inputs['Size'].default_value = .85
    fog.inputs['Saturation'].default_value = 1.45
    fog.inputs['Strength'].default_value = 2.45
    mix = tree.nodes.new('ShaderNodeMix')
    mix.data_type = 'RGBA'
    mix.blend_type = 'ADD'
    mix.inputs[0].default_value = 1.0
    tree.links.new(render.outputs['Emission'], fog.inputs[0])
    tree.links.new(render.outputs['Image'], mix.inputs[6])
    tree.links.new(fog.outputs['Glare'], mix.inputs[7])
    tree.links.new(mix.outputs[2], output.inputs[0])


def compact_png(source):
    """Keep the original, fully compressed sRGB pixels without per-run EXIF,
    timestamps, scene, paths, or render statistics written by Blender.
    """
    data = source.read_bytes()
    result = bytearray(data[:8])
    pos = 8
    while pos < len(data):
        size, tag = struct.unpack_from('>I4s', data, pos)
        end = pos+size+12
        if tag in (b'IHDR', b'sRGB', b'IDAT', b'IEND'):
            result.extend(data[pos:end])
        pos = end
    return result


def main(args):
    if not bpy.app.background:
        raise RuntimeError('Run in Blender background mode (-b)')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parents[1] / 'solbreaker/assets')
    parser.add_argument('--only', type=int, choices=MODELS, nargs='+', default=list(MODELS))
    parser.add_argument('--size', type=int, choices=(384, 512), default=384)
    parser.add_argument('--samples', type=int, default=72)
    opts = parser.parse_args(args)
    opts.output.mkdir(exist_ok=True, parents=True)
    for sku in opts.only:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        hardware()
        MODELS[sku]()
        scene = bpy.context.scene
        studio(scene, opts.size, opts.samples)
        dest = opts.output.resolve() / f'market-{sku}.png'
        with tempfile.TemporaryDirectory() as work:
            rendered = Path(work) / dest.name
            scene.render.filepath = str(rendered)
            bpy.ops.render.render(write_still=True)
            dest.write_bytes(compact_png(rendered))
        print(f'{sku} {dest.stat().st_size:,} bytes', flush=True)


if __name__ == '__main__':
    main(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])

