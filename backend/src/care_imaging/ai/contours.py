"""One normalized CT outline, shared by model output and report rendering."""

MAX_FINDINGS = 3

MAX_CONTOUR_POINTS = 256
MAX_CONTOUR_BYTES = 4096


def valid_finding_box(box):
    """A localized rectangle in top-left normalized [ymin, xmin, ymax, xmax] order."""
    return (
        isinstance(box, list)
        and len(box) == 4
        and all(type(n) is int and 0 <= n <= 1000 for n in box)
        and box[0] < box[2]
        and box[1] < box[3]
    )


def valid_contour(points, box):
    """Vertices use [x, y]. The enclosing box uses [top, left, bottom, right]."""
    if (
        not valid_finding_box(box)
        or not isinstance(points, list)
        or not 3 <= len(points) <= MAX_CONTOUR_POINTS
    ):
        return False
    top, left, bottom, right = box
    for point in points:
        if (
            not isinstance(point, list)
            or len(point) != 2
            or any(type(value) is not int for value in point)
            or not left <= point[0] <= right
            or not top <= point[1] <= bottom
        ):
            return False
    if len({tuple(p) for p in points}) != len(points):
        return False
    # Closing the outline implicitly allows either winding direction.
    twice_area = sum(
        points[i - 1][0] * y - points[i - 1][1] * x for i, (x, y) in enumerate(points)
    )
    return twice_area != 0
