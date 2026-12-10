"""Fit a camera to projected body bounds, independently of the renderer."""

import math


HALF_FOV_RADIANS = math.radians(18)
FRAME_FRACTION = .88


def projected_fit(boxes, yaw, pitch, aspect, orthographic):
    """Return a centred camera target and distance for nonempty XYZ bounds."""
    right = (-math.sin(yaw), math.cos(yaw), 0.)
    up = (-math.cos(yaw)*math.sin(pitch), -math.sin(yaw)*math.sin(pitch), math.cos(pitch))
    forward = (0., 0., 0.) if orthographic else (
        math.cos(yaw)*math.cos(pitch), math.sin(yaw)*math.cos(pitch), math.sin(pitch))

    def support(axis):
        # Maximise the dot product on each box at its extremal corner.
        a, b, c = axis
        i, j, k = (3 if a >= 0 else 0), (4 if b >= 0 else 1), (5 if c >= 0 else 2)
        return max(a*box[i] + b*box[j] + c*box[k] for box in boxes)

    def dot(point, axis):
        return sum(a*b for a, b in zip(point, axis))

    lo = [min(box[i] for box in boxes) for i in range(3)]
    hi = [max(box[i+3] for box in boxes) for i in range(3)]
    center = [(a+b)/2 for a, b in zip(lo, hi)]
    for axis in (right, up):
        mid = (support(axis) - support(tuple(-v for v in axis)))/2
        shift = mid - dot(center, axis)
        center = [a+shift*b for a, b in zip(center, axis)]

    # Each side of the view frustum is a linear inequality in board XYZ.
    # Using each native body's bounds avoids empty corners of a union box.
    tangent = FRAME_FRACTION*math.tan(HALF_FOV_RADIANS)
    planes = (tuple(a+sign*b/(tangent*stretch) for a, b in zip(forward, axis))
              for axis, stretch in ((right, aspect), (up, 1.)) for sign in (-1., 1.))
    distance = max(2., max(support(axis)-dot(center, axis) for axis in planes))
    span = max(4., math.dist(lo, hi))
    return center, span, distance
