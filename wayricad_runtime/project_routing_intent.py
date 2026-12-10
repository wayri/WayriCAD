"""Read saved KiCad routing intent for the electrical analyzers."""
import json
import math
import re
from pathlib import Path

_PROFILE_KEY = 'tuning_profiles_impedance_geometric'
_AUTO = ('Auto', '', None)


def _positive(value, scale=1.):
    return float(value)*scale if type(value) in (int, float) and math.isfinite(value) and value > 0 else None


def _objects(value):
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _priority(row):
    value = row.get('priority')
    return value if type(value) is int and -2**31 <= value < 2**31 else 2**31-1


class ProjectRoutingIntent:
    """Resolve a profile from prioritized saved netclass properties."""

    def __init__(self, board):
        filename = getattr(board, 'GetFileName', lambda: '')()
        self.path = Path(filename).with_suffix('.kicad_pro') if filename else None
        self._stamp = None
        self._native_stamp = None
        self._native_settings = None
        self._project = {}
        self._rules_stamp = None
        self._width_rules = []

    def _read(self):
        if self.path is None:
            return {}
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            self._stamp, self._project = None, {}
            return {}
        stamp = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)
        if stamp != self._stamp:
            with self.path.open(encoding='utf-8-sig') as stream:
                project = json.load(stream)
            if not isinstance(project, dict):
                raise ValueError('KiCad project routing settings have an invalid format.')
            self._project, self._stamp = project, stamp
        return self._project

    def _resolve_native(self, net, classes, patterns, labels):
        # Native pcbnew.LoadBoard is allowed to load PCB geometry without
        # loading its project settings. Rebuild the resolver from saved data,
        # independently of the editor's or worker's board object.
        if self._native_stamp != self._stamp:
            self._native_stamp = self._stamp
            self._native_settings = None
            try:
                import pcbnew
                settings = pcbnew.NET_SETTINGS(None, 'net_settings')
                memberships = {name: {rows} if isinstance(rows, str) else set(rows or [])
                               for name, rows in labels.items()}
                for row in classes:
                    name = row['name']
                    native = pcbnew.NETCLASS(name, name == 'Default')
                    native.SetPriority(_priority(row))
                    if isinstance(row.get('tuning_profile'), str) and row['tuning_profile']:
                        native.SetTuningProfile(row['tuning_profile'])
                    for key, setter in [('track_width',native.SetTrackWidth),('diff_pair_gap',native.SetDiffPairGap)]:
                        if (value := _positive(row.get(key), 1e6)) is not None and value <= 2**31-1:
                            setter(round(value))
                    if name == 'Default':
                        settings.SetDefaultNetclass(native)
                    else:
                        settings.SetNetclass(name,native)
                    for key in row.get('nets') or []:
                        memberships.setdefault(key,set()).add(name)
                for row in patterns:
                    if isinstance(row.get('pattern'),str) and isinstance(row.get('netclass'),str):
                        settings.SetNetclassPatternAssignment(row['pattern'],row['netclass'])
                for name, values in memberships.items():
                    names=pcbnew.STRINGSET()
                    for value in sorted(values):
                        names.add(value)
                    settings.SetNetclassLabelAssignment(name,names)
                self._native_settings = settings
            except (ImportError, AttributeError, RuntimeError, TypeError, ValueError):
                return None
        return self._native_settings.GetEffectiveNetClass(net) if self._native_settings is not None else None

    def for_net(self, net):
        project = self._read()
        settings = project.get('net_settings') or {}
        classes = [row for row in _objects(settings.get('classes')) if isinstance(row.get('name'), str) and row['name']]
        patterns = _objects(settings.get('netclass_patterns'))
        labels = settings.get('netclass_assignments') or {}
        explicit = labels.get(net) or []
        assigned = {explicit} if isinstance(explicit, str) else set(explicit)
        for row in patterns:
            pattern, name = row.get('pattern'), row.get('netclass')
            if isinstance(pattern, str) and pattern and isinstance(name, str):
                glob = re.escape(pattern).replace(r'\*','.*').replace(r'\?','.')
                if re.fullmatch(glob, net):
                    assigned.add(name)
        assigned.update(row.get('name') for row in classes if net in (row.get('nets') or []))
        active = [row for row in classes if row.get('name') in assigned and row.get('name') != 'Default']
        active.sort(key=lambda row: (_priority(row), row['name']))
        default = next((row for row in classes if row.get('name') == 'Default'), None)
        if default:
            active.append(default)
        owner = next((row for row in active if isinstance(row.get('tuning_profile'), str) and row['tuning_profile']), {})
        name = owner.get('tuning_profile')
        class_name = owner.get('name')
        assignment_source = 'saved netclass'
        width = next((row['track_width'] for row in active if _positive(row.get('track_width')) is not None), None)
        gap = next((row['diff_pair_gap'] for row in active if _positive(row.get('diff_pair_gap')) is not None), None)
        native = self._resolve_native(net, classes, patterns, labels) if classes else None
        if native is not None:
            members = [row for row in classes if native.ContainsNetclassWithName(row['name'])]
            active = sorted(members, key=lambda row: (_priority(row), row['name']))
            parent = native.GetTuningProfileParent()
            name = str(native.GetTuningProfile()) if native.HasTuningProfile() else None
            class_name = str(parent.GetName()) if parent else None
            width = _positive(native.GetTrackWidth(), 1e-6)
            gap = _positive(native.GetDiffPairGap(), 1e-6)
            assignment_source = 'KiCad effective netclass'
        board_rules = (project.get('board') or {}).get('design_settings', {}).get('rules') or {}
        min_width = _positive(board_rules.get('min_track_width'))
        custom = bool(self.path and self.path.with_suffix('.kicad_dru').is_file())
        if not name and not active and min_width is None and not custom:
            return {}
        context = dict(netclasses=[row['name'] for row in active], profile_name=name,
                       profile_netclass=class_name, assignment_source=assignment_source if name else None,
                       custom_drc_file_present=custom,
                       board_minimum_track_width_mm=min_width, netclass_track_width_mm=width,
                       netclass_diff_pair_gap_mm=gap, layers={})
        if not name:
            return context
        container = project.get('tuning_profiles') or {}
        profiles = [row for row in _objects(container.get(_PROFILE_KEY)) if row.get('profile_name') == name]
        if len(profiles) != 1:
            context['profile_status'] = 'missing_or_ambiguous_definition'
            return context
        raw = profiles[0]
        context.update(profile_status='resolved', profile_type={0:'single-ended',1:'differential'}.get(raw.get('type')),
                       target_impedance_ohm=_positive(raw.get('target_impedance')),
                       profile_frequency_hz=_positive(raw.get('frequency')),
                       solder_mask_requested=raw.get('model_solder_mask') is True,
                       time_domain_tuning=raw.get('enable_time_domain_tuning') is True)
        for layer in _objects(raw.get('layer_entries')):
            signal = layer.get('signal_layer')
            if not isinstance(signal, str) or not signal:
                continue
            if signal in context['layers']:
                context['layers'][signal] = {'status':'ambiguous_layer'}
                continue
            refs = [ref for key in ('top_reference_layer','bottom_reference_layer')
                    if isinstance(ref := layer.get(key), str) and ref and ref.upper() != 'UNDEFINED']
            context['layers'][signal] = dict(reference_layers=refs, width_mm=_positive(layer.get('width'), 1e-6),
                                              gap_mm=_positive(layer.get('diff_pair_gap'), 1e-6),
                                              tuning_delay_ps_per_mm=_positive(layer.get('delay'), 1e-6),
                                              status='declared')
        return context


    def width_constraint(self, context, net, layer):
        """Review simple per-track limits. Defer ambiguous precedence to native DRC."""
        if not context.get('custom_drc_file_present'):
            return {}
        path = self.path.with_suffix('.kicad_dru')
        try:
            stat = path.stat()
            stamp = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)
            if stamp != self._rules_stamp:
                from .schematic_sexpr import parse
                if stat.st_size > 2*1024*1024:
                    raise ValueError('Custom rules exceed the review input budget.')
                text = path.read_text(encoding='utf-8-sig')
                root = parse('(rules\n'+text+'\n)')
                self._width_rules = [(rule, constraint) for rule in root.nodes('rule')
                                     for constraint in rule.nodes('constraint') if constraint.val() == 'track_width']
                self._rules_stamp = stamp
        except (ValueError, OSError):
            return {'status':'requires_native_drc', 'reason':'Custom width rules could not be read.'}
        for rule, constraint in reversed(self._width_rules):
            scope = rule.get('layer')
            if scope in ('outer', 'inner'):
                if (layer in ('F.Cu','B.Cu')) != (scope=='outer'):
                    continue
            elif scope and scope != layer:
                if re.fullmatch(r'(?:F|B|In[0-9]+)\.Cu', scope):
                    continue
                return {'status':'requires_native_drc', 'rule':rule.val()}
            condition = rule.get('condition').strip()
            match = _match_condition(condition, net, context['netclasses'])
            if match is False:
                continue
            limits = _width_limits(constraint)
            if match is None or not limits:
                return {'status':'requires_native_drc', 'rule':rule.val()}
            return dict(status='ignored' if rule.get('severity')=='ignore' else 'resolved',
                        rule=rule.val(), **limits)
        return {}


def _match_condition(condition, net, classes):
    if not condition:
        return True
    exact = re.fullmatch(r"A\.NetName\s*==\s*'([^'*?\\]+)'", condition)
    if exact:
        return net == exact.group(1)
    netclass = re.fullmatch(r"A\.hasNetclass\(\s*'([^'\\]+)'\s*\)", condition)
    if netclass:
        return netclass.group(1) in classes
    return None


def _width_limits(constraint):
    scale = {'mm':1., 'um':.001, 'mil':.0254, 'in':25.4}
    result = {}
    for node in constraint.children:
        if node.tag not in ('min','opt','max') or len(node.atoms) != 2:
            return {}
        number = re.fullmatch(r'([0-9]+(?:\.[0-9]*)?|\.[0-9]+)(mm|um|mil|in)', node.val())
        if not number or node.tag+'_mm' in result:
            return {}
        value = _positive(float(number.group(1)), scale[number.group(2)])
        if value is None:
            return {}
        result[node.tag+'_mm'] = value
    values = [result[key] for key in ('min_mm','opt_mm','max_mm') if key in result]
    return result if values == sorted(values) else {}


def reference_preference(intent, layer, override):
    """Return the declared references for automatic mode, or no preference."""
    if override not in _AUTO:
        return ()
    return tuple(intent.get('layers', {}).get(layer, {}).get('reference_layers', ()))


def profile_reference_matches(geometry, edge_layer, a, b, width, net, names):
    """Require each declared reference to independently cover the routed span."""
    if len(set(names)) != len(names):
        return []
    candidates = [geometry.reference(edge_layer, a, b, width, name, net) for name in names]
    return candidates if all(candidates) else []


def review_counts(sections):
    checks = [row.get('routing_intent', {}) for row in sections]
    custom = [row.get('custom_track_width', {}) for row in checks]
    return {
        'sections_below_board_minimum':sum(bool(row.get('below_board_minimum')) for row in checks),
        'sections_outside_custom_width_limits':sum(bool(row.get('below_minimum') or row.get('above_maximum')) for row in custom),
        'sections_requiring_native_width_drc':sum(row.get('status') == 'requires_native_drc' for row in custom),
    }


def track_observations(intent, section, custom_width):
    """Compare dimensions with saved rules and compare modeled single-ended Z0."""
    configured = intent.get('layers', {}).get(section['layer'], {})
    width = section['width_mm']
    target_width = configured.get('width_mm') or intent.get('netclass_track_width_mm')
    minimum = intent.get('board_minimum_track_width_mm')
    out = {}
    delay_per_mm = configured.get('tuning_delay_ps_per_mm')
    if delay_per_mm is not None and intent.get('time_domain_tuning'):
        out['configured_tuning_delay_ns'] = delay_per_mm*section['length_mm']/1000
    if target_width is not None:
        out.update(preferred_width_mm=target_width, width_delta_mm=width-target_width,
                   width_source='tuning_profile' if configured.get('width_mm') else 'netclass')
    if minimum is not None:
        out.update(minimum_width_mm=minimum, below_board_minimum=width+1e-6 < minimum)
    if custom_width:
        rule = dict(custom_width)
        if rule['status'] == 'resolved':
            rule['below_minimum'] = width+1e-6 < rule.get('min_mm', -math.inf)
            rule['above_maximum'] = width-1e-6 > rule.get('max_mm', math.inf)
        out['custom_track_width'] = rule
    target = intent.get('target_impedance_ohm')
    z0 = section.get('impedance_ohm') if section.get('status') == 'ok' else None
    if target is not None and intent.get('profile_type') == 'single-ended':
        out.update(target_impedance_ohm=target,
                   impedance_delta_percent=(z0-target)/target*100 if z0 is not None else None)
    return out
