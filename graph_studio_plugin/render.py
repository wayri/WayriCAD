"""Matplotlib rendering shared by preview, native schematic images and export."""
from io import BytesIO
import math

from wayricad_runtime.schematic_sexpr import quote


def _configure_plot_backend():
    """Keep standalone rendering off GUI auto-discovery.

    Box/violin artists can inspect rcParams and otherwise resolve an automatic
    Tk backend, even when using Figure directly. The companion owns this
    process; its desktop UI creates FigureCanvasWxAgg explicitly and continues
    to use that canvas. No pyplot-managed figures are created by this module.
    Import remains lazy so legacy native-vector export needs no Matplotlib.
    """
    import matplotlib
    # Only query get_backend() when a backend is already resolved so an unset
    # backend never triggers Tk auto-discovery.
    backend = (matplotlib.rcParams._get_backend_or_none()
               if hasattr(matplotlib.rcParams, '_get_backend_or_none')
               else matplotlib.rcParams.get('backend'))
    if backend is not None and str(matplotlib.get_backend() or '').lower().startswith('wx'):
        return matplotlib
    matplotlib.use('Agg')
    return matplotlib


def symbol_graphics(result, width=100, height=60):
    """Return native pinless-symbol graphics in mm (monochrome KiCad style).

    All finite samples are retained. Plot text/lines become actual symbol body
    graphics, so native movement, rotation and duplication carry the whole plot.
    """
    from .catalogue import LEGACY_KINDS
    if result['kind'] not in LEGACY_KINDS:
        from .advanced_render import native_graphics
        return native_graphics(result, width, height)
    width, height = float(width), float(height)
    if not 30 <= width <= 250 or not 25 <= height <= 180:
        raise ValueError('Graph dimensions must be 30–250 × 25–180 mm.')
    parts = []
    def line(points, dash='default'):
        if len(points) >= 2:
            pts = ' '.join(f'(xy {x:.6g} {-y:.6g})' for x, y in points)
            parts.append(f'(polyline (pts {pts}) (stroke (width 0.2) (type {dash})) (fill (type none)))')
    def text(value, x, y, size=.9):
        parts.append(f'(text {quote(value)} (at {x:.6g} {-y:.6g} 0) (effects (font (size {size:g} {size:g}))))')
    left, right, top, bottom = -width/2, width/2, -height/2, height/2
    line([(left, top), (right, top), (right, bottom), (left, bottom), (left, top)])
    text(result.get('title', 'Graph'), 0, top+2, 1.2)
    kind = result['kind']
    groups = (['magnitude_db', 'phase_deg'] if kind == 'bode' else [None])
    for group_index, quantity in enumerate(groups):
        traces = [t for t in result['traces'] if quantity is None or t.get('quantity') == quantity]
        plot_top = top + 5 + group_index*(height-10)/len(groups)
        plot_bottom = top + 5 + (group_index+1)*(height-10)/len(groups) - 6
        plot_left, plot_right = left+10, right-3
        xlog = kind in {'semilogx', 'loglog', 'bode'}
        ylog = kind in {'semilogy', 'loglog'}
        transformed = []
        for trace in traces:
            samples = []
            for x, y in zip(trace.get('x', result['x']), trace['y']):
                if x is None or y is None or not math.isfinite(x) or not math.isfinite(y):
                    samples.append(None)
                    continue
                if kind == 'polar':
                    x, y = y*math.cos(x), y*math.sin(x)
                if (xlog and x <= 0) or (ylog and y <= 0):
                    samples.append(None)
                    continue
                samples.append((math.log10(x) if xlog else x, math.log10(y) if ylog else y))
            transformed.append((trace, samples))
        finite = [point for _, samples in transformed for point in samples if point is not None]
        if not finite:
            text('No finite samples', 0, (plot_top+plot_bottom)/2)
            continue
        xmin, xmax = min(p[0] for p in finite), max(p[0] for p in finite)
        ymin, ymax = min(p[1] for p in finite), max(p[1] for p in finite)
        if kind in {'area', 'bar'}:
            ymin, ymax = min(ymin, 0), max(ymax, 0)
        if kind == 'polar':
            bound = max(abs(v) for p in finite for v in p) or 1
            xmin = ymin = -bound
            xmax = ymax = bound
        if xmin == xmax:
            xmin, xmax = xmin-.5, xmax+.5
        if ymin == ymax:
            ymin, ymax = ymin-.5, ymax+.5
        def project(point):
            x, y = point
            if kind == 'polar':
                diameter = min(plot_right-plot_left, plot_bottom-plot_top)
                return ((plot_left+plot_right)/2 + x/(xmax-xmin)*diameter,
                        (plot_top+plot_bottom)/2 - y/(ymax-ymin)*diameter)
            return (plot_left + (x-xmin)/(xmax-xmin)*(plot_right-plot_left),
                    plot_bottom - (y-ymin)/(ymax-ymin)*(plot_bottom-plot_top))
        line([(plot_left, plot_top), (plot_left, plot_bottom), (plot_right, plot_bottom)])
        for step in range(4):
            fraction = step/3
            x = xmin + fraction*(xmax-xmin)
            y = ymin + fraction*(ymax-ymin)
            px, py = project((x, y))
            line([(px, plot_bottom), (px, plot_bottom+.7)])
            line([(plot_left-.7, py), (plot_left, py)])
            text(f'{10**x if xlog else x:.3g}', px, plot_bottom+1.6, .65)
            text(f'{10**y if ylog else y:.3g}', plot_left-4, py, .65)
        for index, (trace, samples) in enumerate(transformed):
            dash = ('default', 'dash', 'dot', 'dash_dot')[index % 4]
            run = []
            for point in samples + [None]:
                if point is None:
                    if kind == 'area' and run:
                        baseline = project((xmin, 0))[1]
                        run = [(run[0][0], baseline), *run, (run[-1][0], baseline), (run[0][0], baseline)]
                    line(run, dash)
                    run = []
                    continue
                x, y = project(point)
                if kind == 'scatter':
                    line([(x-.3, y), (x+.3, y)], dash)
                    line([(x, y-.3), (x, y+.3)], dash)
                elif kind == 'bar':
                    base = project((point[0], 0))[1]
                    half = min(1, (plot_right-plot_left)/len(samples)*.4)
                    line([(x-half, base), (x-half, y), (x+half, y), (x+half, base)], dash)
                else:
                    run.append((x, y))
            text(trace['label'], plot_left+10+index*18, plot_top+1, .7)
        text('Phase (deg)' if quantity == 'phase_deg' else 'Magnitude (dB)' if quantity else 'Imaginary' if kind == 'nyquist' else result.get('ylabel', 'y'),
             left+5, plot_top-1.1, .7)
        text('Re / Im' if kind == 'nyquist' else 'Cartesian projection of polar curve' if kind == 'polar' else result.get('xlabel', 'x'),
             (plot_left+plot_right)/2, plot_bottom+3.3, .7)
    return '\n'.join(parts)


def draw(result, figure=None):
    _configure_plot_backend()
    from .catalogue import LEGACY_KINDS
    if result['kind'] not in LEGACY_KINDS:
        from .advanced_render import draw_advanced
        return draw_advanced(result, figure)
    from matplotlib.figure import Figure
    figure = figure or Figure(figsize=(8, 5), dpi=120)
    figure.clear()
    kind = result['kind']
    ax = figure.add_subplot(211 if kind == 'bode' else 111,
                            projection='polar' if kind == 'polar' else None)
    phase_ax = figure.add_subplot(212, sharex=ax) if kind == 'bode' else None
    for trace in result['traces']:
        target = phase_ax if trace.get('quantity') == 'phase_deg' else ax
        x = trace.get('x', result['x'])
        y = [float('nan') if v is None else v for v in trace['y']]
        if kind == 'scatter':
            target.scatter(x, y, label=trace['label'], s=10)
        elif kind == 'bar':
            target.bar(x, y, label=trace['label'], alpha=.65)
        elif kind == 'area':
            target.fill_between(x, y, label=trace['label'], alpha=.45)
        else:
            target.plot(x, y, label=trace['label'])
    if kind in {'semilogx', 'loglog', 'bode'}:
        ax.set_xscale('log')
    if kind in {'semilogy', 'loglog'}:
        ax.set_yscale('log')
    ax.set_title(result.get('title', ''))
    ax.set_xlabel('Real' if kind == 'nyquist' else result.get('xlabel', 'x'))
    ax.set_ylabel('Imaginary' if kind == 'nyquist' else 'Magnitude (dB)' if kind == 'bode' else result.get('ylabel', 'y'))
    for target in (ax, phase_ax):
        if target is not None:
            target.grid(True, alpha=.25)
            if target.lines or target.collections or target.containers:
                target.legend(fontsize=8)
    if phase_ax is not None:
        phase_ax.set_ylabel('Phase (degrees)')
        phase_ax.set_xlabel(result.get('xlabel', 'Frequency (Hz)'))
    figure.tight_layout()
    return figure


def png(result):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    figure = draw(result)
    FigureCanvasAgg(figure)
    output = BytesIO()
    figure.savefig(output, format='png', dpi=120)
    return output.getvalue()
