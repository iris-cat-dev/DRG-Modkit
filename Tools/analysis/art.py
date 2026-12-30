"""Blender-independent checks. Indices always refer to the unmodified source mesh."""
from collections import defaultdict, namedtuple
from math import hypot, isfinite, sqrt
from statistics import median

Triangle = namedtuple('Triangle', 'face vertices uv slot')


class Findings:
    def __init__(self):
        self.items = {}

    def add(self, code, severity='review', faces=(), **sample):
        item = self.items.setdefault(code, dict(severity=severity, count=0, faces=set(), examples=[]))
        item['count'] += 1
        item['faces'].update(faces)
        if sample and len(item['examples']) < 16:
            item['examples'].append(dict(faces=list(faces), **sample))

    def report(self):
        return {key: dict(item, faces=sorted(item['faces'])) for key, item in self.items.items()}


def status(meshes):
    levels = {v['severity'] for mesh in meshes for v in mesh['findings'].values()}
    return next((s for s in ('error', 'untested', 'review') if s in levels), 'clear')


class Image:
    def __init__(self, name, width, height, pixels):
        if not width or not height or len(pixels) != width * height * 4:
            raise ValueError('需要已解码的 RGBA 像素：' + name)
        self.name, self.width, self.height, self.pixels = name, width, height, pixels

    def sample(self, uv):
        # Blender's first pixel is at the lower left, as is UV (0, 0).
        x = max(0, min(self.width - 1, int(uv[0] * self.width)))
        y = max(0, min(self.height - 1, int(uv[1] * self.height)))
        index = 4 * (x + y * self.width)
        return self.pixels[index:index + 4]


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    return a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0]


def determinant(uv):
    a, b = sub(uv[1], uv[0]), sub(uv[2], uv[0])
    return a[0]*b[1] - a[1]*b[0]


def stretch(a, b, uv, area3, area2, aspect):
    # Singular value ratio of the world -> texel map via trace(J^T J) / |det J|.
    pa, pb = sub(uv[1], uv[0]), sub(uv[2], uv[0])
    u, v = (pa[0] * aspect, pa[1]), (pb[0] * aspect, pb[1])
    trace = (dot(u, u)*dot(b, b) + dot(v, v)*dot(a, a) - 2*dot(a, b)*dot(u, v)) / (area3*area2*aspect)
    return (trace + sqrt(max(0, trace*trace - 4))) / 2


def overlaps(first, second):
    # Strict separating axes: a single common edge or corner is not an overlap.
    for triangle in (first, second):
        for i, point in enumerate(triangle):
            dx, dy = sub(triangle[i - 1], point)
            a = [dx*(y - point[1]) - dy*(x - point[0]) for x, y in first]
            b = [dx*(y - point[1]) - dy*(x - point[0]) for x, y in second]
            if min(max(a), max(b)) - max(min(a), min(b)) <= 1e-14:
                return False
    return True


def check_overlap(triangles, log):
    # Collapse exact stacks first; large mirrored/reused atlases otherwise create quadratic reports.
    unique, queue = {}, []
    for tri in triangles:
        key = tuple(sorted(tri.uv))
        previous = unique.get(key)
        if previous is not None:
            mirrored = determinant(previous.uv) * determinant(tri.uv) < 0
            log.add('uvMirrorStack' if mirrored else 'uvStack', faces=[previous.face, tri.face])
            continue
        unique[key] = tri
        x, y = zip(*tri.uv)
        queue.append((min(x), max(x), min(y), max(y), tri))
    active = []
    for left, right, low, high, tri in sorted(queue, key=lambda row: row[0]):
        active = [entry for entry in active if entry[0] > left]
        for _, bottom, top, other in active:
            if top > low and high > bottom and overlaps(tri.uv, other.uv):
                log.add('uvOverlap', faces=[other.face, tri.face], pair=[other.face, tri.face])
        active.append((right, low, high, tri))


def mix(a, b, t):
    return tuple(x + (y - x)*t for x, y in zip(a, b))


def distance(a, b):
    return max(abs(x - y) for x, y in zip(a, b))


def seam_color(side, image, t):
    # Same direction along the physical edge on both faces, ~1 texel inside each island.
    a, b, tip = side
    point = mix(a, b, t)
    dx, dy = sub(tip, point)
    length = hypot(dx * image.width, dy * image.height)
    return image.sample(mix(point, tip, 1 / max(4, length)))


def check_edges(valid, areas, textures, log):
    edges = defaultdict(list)
    links = defaultdict(list)
    seam_count = sampled = 0
    for index, tri in enumerate(valid):
        for i in range(3):
            a, b = i - 1, i
            if tri.vertices[a] > tri.vertices[b]:
                a, b = b, a
            key = tri.vertices[a], tri.vertices[b]
            edges[key].append((index, (tri.uv[a], tri.uv[b], tri.uv[i - 2])))
    for edge, sides in edges.items():
        if len(sides) < 2:
            continue
        if len(sides) > 2:
            log.add('nonManifold', faces=[valid[i].face for i, _ in sides], edge=edge)
            continue
        (i, a), (j, b) = sides
        first, second = valid[i], valid[j]
        images, others = textures[first.slot], textures[second.slot]
        if images == others and all(distance(a[k], b[k]) <= 1e-6 for k in (0, 1)):
            links[i].append(j)
            links[j].append(i)
            continue
        seam_count += 1
        for image, other in zip(images, others):
            sampled += 1
            delta = max(distance(seam_color(a, image, t), seam_color(b, other, t)) for t in (.15, .35, .5, .65, .85))
            if delta > .25:
                log.add('seamColor', faces=[first.face, second.face], edge=edge,
                        images=[image.name, other.name], maxDelta=delta)
    visited = set()
    islands = 0
    for index, tri in enumerate(valid):
        if index in visited:
            continue
        islands += 1
        stack, faces, area = [index], set(), 0
        while stack:
            i = stack.pop()
            if i not in visited:
                visited.add(i)
                area += areas[i]
                faces.add(valid[i].face)
                stack.extend(links[i])
        images = textures[tri.slot]
        if not images and area < 1e-6:
            log.add('microIsland', faces=sorted(faces), uvArea=area)
        for img in images:
            pixels = area * img.width * img.height
            if pixels < 4:
                log.add('microIsland', faces=sorted(faces), pixels=pixels, image=img.name)
    return dict(islands=islands, seams=seam_count, sampledSeamPairs=sampled)


def check_paint(tri, images, zones, log, changes):
    if not images:
        return
    center = tuple(sum(x)/3 for x in zip(*tri.uv))
    probes = [center] + [mix(center, p, .7) for p in tri.uv]
    for image in images:
        pixels = [image.sample(p) for p in probes]
        if not all(isfinite(v) for color in pixels for v in color):
            log.add('invalidPixels', 'error', [tri.face], image=image.name)
            return
        if max(c[3] for c in pixels) < .05:
            log.add('transparent', faces=[tri.face], image=image.name, zones=zones)
        if zones and (all(max(c[:3]) < .003 for c in pixels) or all(min(c[:3]) > .995 for c in pixels)):
            log.add('blindSolid', faces=[tri.face], image=image.name, zones=zones)
        if image is images[0]:
            base = pixels
            continue
        delta = max(distance(a[:3], b[:3]) for a, b in zip(base, pixels))
        changed = changes[image.name]
        if delta > .05:
            changed.add(tri.face)
        if any((a[3] < .5) != (b[3] < .5) for a, b in zip(base, pixels)):
            log.add('variantAlpha', faces=[tri.face], image=image.name, zones=zones)
        contrast = [max(distance(c[:3], sample[0][:3]) for c in sample[1:]) for sample in (base, pixels)]
        if max(contrast) > .25 and min(contrast) < .02:
            log.add('variantDetail', faces=[tri.face], image=image.name, contrast=contrast, zones=zones)


def surface(points, triangles, textures, limbs, handedness, log):
    """World-space points, per-slot ordered images, named sets of limb vertex indices."""
    bounds = [(min(row), max(row)) for row in zip(*points)]
    changes, regions, atlas = defaultdict(set), defaultdict(set), defaultdict(list)
    density, valid, areas = defaultdict(list), [], []
    for tri in triangles:
        p, q, r = (points[i] for i in tri.vertices)
        a, b = sub(q, p), sub(r, p)
        normal = cross(a, b)
        area3 = sqrt(dot(normal, normal))
        if not area3:
            log.add('degenerateGeometry', 'error', [tri.face])
            continue
        center = [(x + y + z) / 3 for x, y, z in zip(p, q, r)]
        zones = []
        lower, upper = bounds[2]
        if handedness * normal[2] < -.6 * area3 or (upper > lower and center[2] < lower + .15*(upper - lower)):
            zones.append('bottom')
        if any(hi > lo and abs(center[k] - (hi + lo)/2) > .35*(hi - lo) for k, (lo, hi) in enumerate(bounds[:2])):
            zones.append('extremities')
        zones.extend('group:' + key for key, ids in limbs.items() if any(v in ids for v in tri.vertices))
        for zone in zones:
            regions[zone].add(tri.face)
        if not all(isfinite(v) for uv in tri.uv for v in uv):
            log.add('invalidUV', 'error', [tri.face])
            continue
        area2 = determinant(tri.uv)
        if abs(area2) <= 1e-14:
            log.add('degenerateUV', 'error', [tri.face])
            continue
        if area2 < 0:
            log.add('flippedUV', faces=[tri.face])
        if any(v < 0 or v > 1 for uv in tri.uv for v in uv):
            log.add('outsideAtlas', 'untested', [tri.face])
            continue
        images = textures[tri.slot]
        image = images[0] if images else None
        ratio = stretch(a, b, tri.uv, area3, abs(area2), image.width / image.height if image else 1)
        if ratio > 4:
            log.add('stretch', faces=[tri.face], ratio=ratio)
        density[image].append((tri.face, sqrt(abs(area2)/area3)))
        atlas[image].append(tri)
        valid.append(tri)
        areas.append(abs(area2) / 2)
        check_paint(tri, images, zones, log, changes)
    for image, group in atlas.items():
        check_overlap(group, log)
        typical = median(v for face, v in density[image])
        for face, value in density[image]:
            if not .25 <= value / typical <= 4:
                log.add('density', faces=[face], relative=value / typical)
    stats = check_edges(valid, areas, textures, log)
    stats.update(regions={k: sorted(v) for k, v in regions.items()},
                 changedFaces={k: sorted(v) for k, v in changes.items()}, validTriangles=len(valid))
    return stats
