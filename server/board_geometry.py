"""Board perimeter geometry in millimetres. Arc angles are counterclockwise."""

import math
from dataclasses import dataclass, replace
from math import dist, hypot

EPS = 0.00001
UNIT = 0.00000254


def number(v, name, positive=False):
    if type(v) not in (int, float) or not -5000 <= v <= 5000 or (positive and v <= EPS):
        raise ValueError(f"Invalid {name}")
    return v


def point(p):
    if not isinstance(p, (list, tuple)) or len(p) != 2:
        raise ValueError("Expected an [x, y] point in mm")
    return tuple(number(x, "coordinate") for x in p)


def polar(c, r, a):
    rad = math.radians(a)
    return c[0] + r * math.cos(rad), c[1] + r * math.sin(rad)


def sub(p, q):
    return p[0] - q[0], p[1] - q[1]


def cross(a, b):
    return a[0]*b[1] - a[1]*b[0]


@dataclass(frozen=True)
class Edge:
    start: tuple
    end: tuple
    width: float = 0.
    center: tuple = ()
    radius: float = 0.
    angle: float = 0.
    sweep: float = 0.

    def reverse(self):
        return replace(self, start=self.end, end=self.start)

    def at(self, fraction):
        if self.center:
            return polar(self.center, self.radius, self.angle + fraction*self.sweep)
        return tuple(a + (b-a)*fraction for a, b in zip(self.start, self.end))

    def gap(self, p):
        if self.center:
            x, y = sub(p, self.center)
            if (math.degrees(math.atan2(y, x)) - self.angle) % 360 <= self.sweep:
                return abs(hypot(x, y) - self.radius)
            return min(dist(p, self.start), dist(p, self.end))
        x, y = sub(p, self.start)
        u, v = sub(self.end, self.start)
        t = (x*u+y*v) / (u*u+v*v) if u or v else 0
        return dist(p, self.at(max(0, min(1, t))))

    def difference(self, other):
        if bool(self.center) != bool(other.center):
            return math.inf
        ends = min(max(dist(self.start, q.start), dist(self.end, q.end)) for q in (other, other.reverse()))
        if not self.center:
            return ends
        delta = max(dist(self.center, other.center), abs(self.radius-other.radius))
        if self.sweep == other.sweep == 360:
            return delta
        return max(delta, ends, dist(self.at(.5), other.at(.5)))


def arc(c, r, a, b, width=0):
    c = point(c)
    number(r, "radius_mm", True)
    number(a, "start_angle")
    number(b, "end_angle")
    if a == b or abs(a-b) > 360:
        raise ValueError("Arc sweep must be in (0, 360] degrees")
    return Edge(polar(c, r, a), polar(c, r, b), width, c, r, a % 360, (b-a) % 360 or 360)


def geometry(tracks, arcs, circles, width):
    number(width, "width_mm", True)
    result = []
    for kind, group in (("track", tracks), ("arc", arcs), ("circle", circles)):
        if group is None:
            continue
        if not isinstance(group, list) or len(result)+len(group) > 1000:
            raise ValueError("Supply lists totalling at most 1000 primitives")
        for item in group:
            keys = {"start", "end"} if kind == "track" else {"center", "radius_mm"}
            if kind == "arc":
                keys |= {"start_angle", "end_angle"}
            if not isinstance(item, dict) or set(item) - {"width_mm"} != keys:
                raise ValueError(f"Expected {kind} fields {sorted(keys)} and optional width_mm")
            w = number(item.get("width_mm", width), "width_mm", True)
            if kind == "track":
                edge = Edge(point(item["start"]), point(item["end"]), w)
                if dist(edge.start, edge.end) <= EPS:
                    raise ValueError("Zero-length track")
            else:
                edge = arc(item["center"], item["radius_mm"], item.get("start_angle", 0), item.get("end_angle", 360), w)
            if any(edge.difference(e) < EPS for e in result):
                raise ValueError("Duplicate mechanical primitive")
            result.append(edge)
    if not result:
        raise ValueError("No mechanical geometry requested")
    return result


def rectangle(w, h, r, width, origin):
    for v in (w, h, width):
        number(v, "outline dimension", True)
    if number(r, "corner_radius_mm") < 0 or r and (r <= EPS or min(w, h)-2*r <= EPS):
        raise ValueError("Radius must be zero or strictly below half the smaller dimension")
    if origin == "bottom_left":
        x, y = 0, 0
    elif origin == "center":
        x, y = -w/2, -h/2
    else:
        x, y = point(origin)
    X, Y = x+w, y+h
    edges = [Edge((x, y+r), (x, Y-r), width), Edge((x+r, Y), (X-r, Y), width),
             Edge((X, Y-r), (X, y+r), width), Edge((X-r, y), (x+r, y), width)]
    if r:
        for i, c in enumerate(((x+r, Y-r), (X-r, Y-r), (X-r, y+r), (x+r, y+r))):
            a = (90-90*i) % 360
            edges.insert(2*i+1, arc(c, r, a, a+90, width).reverse())
    return edges


def intersections(e, f):
    """Candidates on both finite segments, including tangencies and overlaps."""
    if e.center and not f.center:
        return intersections(f, e)
    points = [e.start, e.end, f.start, f.end]
    if not e.center:
        dx, dy = d = sub(e.end, e.start)
        if not f.center:
            v = sub(f.end, f.start)
            if cross(d, v):
                points.append(e.at(cross(sub(f.start, e.start), v)/cross(d, v)))
        else:
            x, y = sub(f.center, e.start)
            length = hypot(dx, dy)
            t = (x*dx+y*dy)/length
            h = f.radius**2 - (cross(d, (x, y))/length)**2
            if h >= -1e-10:
                for s in (-1, 1):
                    points.append(e.at((t+s*math.sqrt(max(0, h)))/length))
    else:
        dx, dy = sub(f.center, e.center)
        d = hypot(dx, dy)
        if d <= EPS:
            points.extend((e.at(.5), f.at(.5)))
        else:
            x = (d*d + e.radius**2 - f.radius**2)/(2*d)
            h = e.radius**2-x*x
            if h >= -1e-10:
                for s in (-1, 1):
                    y = s*math.sqrt(max(0, h))
                    points.append((e.center[0]+(x*dx-y*dy)/d, e.center[1]+(x*dy+y*dx)/d))
    return [p for p in points if e.gap(p) <= EPS and f.gap(p) <= EPS]


def loop(edges):
    """Resolve unique adjacency, reject branches/crossings and orient clockwise."""
    if not 1 <= len(edges) <= 1000:
        raise ValueError("Expected one outline with 1..1000 segments")
    if len(edges) == 1 and edges[0].sweep == 360:
        e = edges[0]
        return [arc(e.center, e.radius, a, a+90, e.width).reverse() for a in (270, 180, 90, 0)]
    left, result = list(edges[1:]), [edges[0]]
    if any(dist(e.start, e.end) <= EPS for e in edges):
        raise ValueError("Zero length or additional closed contour")
    while left:
        p = result[-1].end
        found = [(i, f) for i, e in enumerate(left) for f in (e, e.reverse()) if dist(p, f.start) <= EPS]
        if len(found) != 1 or dist(p, result[0].start) <= EPS:
            raise ValueError("Open contour, branches, duplicates or multiple loops")
        i, e = found[0]
        result.append(e)
        del left[i]
    if dist(result[-1].end, result[0].start) > EPS:
        raise ValueError("Open perimeter")
    area = 0
    for i, e in enumerate(result):
        for j, f in enumerate(result[:i]):
            if e.difference(f) <= EPS:
                raise ValueError("Duplicate perimeter edge")
            for p in intersections(e, f):
                if not ((j == i-1 and dist(p, e.start) <= EPS) or
                        (not j and i == len(result)-1 and dist(p, e.end) <= EPS)):
                    raise ValueError("Self-intersecting perimeter")
        area += cross(e.start, e.end)
        if e.center:
            a = math.radians(e.sweep)
            sign = 1 if dist(e.start, e.at(0)) <= EPS else -1
            area += sign * e.radius**2 * (a - math.sin(a))
    if abs(area) <= EPS**2:
        raise ValueError("Zero-area outline")
    return result if area < 0 else [e.reverse() for e in reversed(result)]


def bounds(edges):
    pts = [p for e in edges for p in (e.start, e.end)]
    for e in edges:
        if e.center:
            pts.extend(polar(e.center, e.radius, a) for a in range(0, 360, 90)
                       if (a-e.angle) % 360 <= e.sweep)
    if not pts:
        return None
    x, y = zip(*pts)
    return [min(x), min(y), max(x), max(y)]


def inside(p, outline):
    """Ray parity with arcs split at their y extrema."""
    count = 0
    for e in outline:
        if not e.center:
            a, b = e.start, e.end
            if (a[1] > p[1]) != (b[1] > p[1]):
                count += a[0]+(p[1]-a[1])*(b[0]-a[0])/(b[1]-a[1]) > p[0]
        else:
            c, r = e.center, e.radius
            breaks = [e.angle] + [v for v in (90, 270, 450, 630) if e.angle < v < e.angle+e.sweep] + [e.angle+e.sweep]
            for a, b in zip(breaks, breaks[1:]):
                if (polar(c, r, a)[1] > p[1]) != (polar(c, r, b)[1] > p[1]):
                    sign = 1 if math.cos(math.radians((a+b)/2)) > 0 else -1
                    count += c[0] + sign*math.sqrt(max(0, r*r-(p[1]-c[1])**2)) > p[0]
    return bool(count % 2)


def region_edges(points):
    if len(points) > 1 and dist(points[0], points[-1]) <= EPS:
        points = points[:-1]
    return [Edge(a, b) for a, b in zip(points, points[1:]+points[:1])]


def verify(edges, shape, regions, tolerance=.001, check_regions=True):
    """Compare exact lines/arcs, then check the separately tessellated stack."""
    issues = []
    deviations = []
    def summary(items):
        box = bounds(items)
        return dict(segments=len(items), bounds_mm=box,
                    width_mm=box[2]-box[0] if box else None, height_mm=box[3]-box[1] if box else None)
    report = dict(mechanical=summary(edges), board_shape=summary(shape), mismatches=issues,
                  board_regions=[summary(region_edges(ps)) for ps in regions] if check_regions else None)
    for name, items in (("mechanical", edges), ("board_shape", shape)):
        try:
            ordered = loop(items)
            if name == "mechanical":
                edges = ordered
        except ValueError as exc:
            issues.append(dict(source=name, reason=str(exc)))
    if len(edges) != len(shape):
        issues.append(dict(source="board_shape", reason="Segment count mismatch"))
    remaining = list(shape)
    for i, e in enumerate(edges):
        if not remaining:
            break
        f = min(remaining, key=e.difference)
        error = e.difference(f)
        if math.isfinite(error):
            remaining.remove(f)
            deviations.append(error)
        if error > tolerance:
            issues.append(dict(source="board_shape", segment=i, reason="Segment differs or is missing",
                               deviation_mm=error if math.isfinite(error) else None))
    if check_regions:
        if len(regions) != 1 or len(regions[0]) < 3:
            issues.append(dict(source="board_regions", reason="Expected a single stack contour"))
        elif edges:
            polygon = region_edges(regions[0])
            delta = max(abs(a-b) for a, b in zip(bounds(edges), bounds(polygon)))
            deviations.append(delta)
            if delta > tolerance:
                issues.append(dict(source="board_regions", reason="Bounds mismatch", deviation_mm=delta))
            # AD24 uses tangent polygons at roughly 7.5 degree intervals.
            # Only the curved portion may consume the approximation allowance.
            worst = excess = 0.
            for src, dst in ((edges, polygon), (polygon, edges)):
                for e in src:
                    n = max(4, math.ceil(e.sweep/3))
                    for i in range(n+1):
                        p = e.at(i/n)
                        nearest = min(dst, key=lambda f: f.gap(p))
                        gap = nearest.gap(p)
                        radius = max(e.radius, nearest.radius)
                        worst = max(worst, gap)
                        excess = max(excess, gap-radius*(1/math.cos(math.radians(3.75))-1))
            report["region_tessellation_deviation_mm"] = worst
            deviations.append(excess)
            if excess > tolerance:
                issues.append(dict(source="board_regions", reason="Contour mismatch beyond tessellation allowance",
                                   deviation_mm=excess))
    report.update(valid=not issues, max_deviation_mm=max(deviations, default=None), tolerance_mm=tolerance)
    return report
