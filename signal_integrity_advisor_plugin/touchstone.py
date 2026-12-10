"""Bounded Touchstone 2.x import of full conventional S matrices."""
from __future__ import annotations

import cmath
import math
import re


def _count(headers, key, maximum):
    field = headers.get(key, '')
    if not re.fullmatch(r'[0-9]{1,5}', field) or not 1 <= int(field) <= maximum:
        raise ValueError(f'[{key}] must declare an integer between 1 and {maximum}.')
    return int(field)


def read_full_network(text, *, to_port, from_port, filename_ports):
    """Return a sampled coefficient at the declared reference without transformation."""
    headers = {}
    option = None
    tokens = []
    state = 'header'
    previous_key = None
    known = {'version', 'number of ports', 'number of frequencies', 'two-port data order',
             'reference', 'matrix format'}
    for line in text.splitlines():
        line = line.split('!', 1)[0].strip()
        if not line:
            continue
        if state == 'end':
            raise ValueError('Unexpected content after Touchstone [End].')
        if not headers and not line.lower().startswith('[version]'):
            raise ValueError('Touchstone 2.x must start with [Version].')
        if line.startswith('['):
            match = re.fullmatch(r'\[([^\]]+)\]\s*(.*)', line)
            if match is None:
                raise ValueError('Malformed Touchstone keyword.')
            key, value = match.group(1).lower(), match.group(2)
            if key == 'network data' and state == 'header' and not value:
                state = 'data'
            elif key == 'end' and state == 'data' and not value:
                state = 'end'
            elif state == 'header' and key in known and key not in headers:
                headers[key] = value
                previous_key = key
            else:
                raise ValueError(f'Unsupported, duplicate, or misplaced Touchstone keyword [{key}].')
        elif state == 'header' and line.startswith('#') and option is None:
            option = line[1:].lower().split()
            previous_key = None
        elif state == 'header' and previous_key == 'reference':
            headers['reference'] += ' ' + line
        elif state == 'data':
            tokens.extend(line.split())
        else:
            raise ValueError('Expected a Touchstone option line, keyword, or [Network Data].')
    version = headers.get('version')
    if version not in ('2.0', '2.1') or state != 'end':
        raise ValueError('Expected Touchstone 2.0 or 2.1 with [Network Data] and [End].')
    ports = _count(headers, 'number of ports', 32)
    count = _count(headers, 'number of frequencies', 10001)
    if filename_ports is not None and ports != filename_ports:
        raise ValueError('Touchstone port count disagrees with the file extension.')
    if any(type(port) is not int or not 1 <= port <= ports for port in (to_port, from_port)):
        raise ValueError(f'Port numbers must be integers between 1 and {ports}.')
    if headers.get('matrix format', 'full').lower() != 'full':
        raise ValueError('Use a full Touchstone S matrix.')
    units = {'hz': 1., 'khz': 1e3, 'mhz': 1e6, 'ghz': 1e9}
    if (option is None or len(option) != 5 or option[0] not in units
            or option[1] != 's' or option[2] not in ('ri', 'ma', 'db') or option[3] != 'r'):
        raise ValueError('Use an explicit Touchstone option line: # Hz|kHz|MHz|GHz S RI|MA|DB R <ohms>.')
    references = headers.get('reference')
    try:
        option_reference = float(option[4])
        refs = [float(value) for value in references.split()] if references is not None else [option_reference]
    except ValueError as exc:
        raise ValueError('Touchstone reference values must be numbers in ohms.') from exc
    if not math.isfinite(option_reference) or option_reference <= 0:
        raise ValueError('Use a finite positive option-line reference impedance.')
    if (len(refs) != (ports if references is not None else 1)
            or not all(math.isfinite(value) and value > 0 and value == refs[0] for value in refs)):
        raise ValueError('Use the same positive real reference impedance for every port.')
    order = headers.get('two-port data order')
    if (ports == 2 and order not in ('12_21', '21_12')) or (ports != 2 and order is not None):
        raise ValueError('A two-port file needs [Two-Port Data Order] 12_21 or 21_12.')
    pair = ((from_port-1)*ports + to_port-1 if order == '21_12'
            else (to_port-1)*ports + from_port-1)
    width = 1 + 2*ports*ports
    if len(tokens) != count*width:
        raise ValueError('Touchstone frequency count does not match complete S-matrix records.')
    try:
        numbers = [float(token) for token in tokens]
    except ValueError as exc:
        raise ValueError('Touchstone S data contains a nonnumeric value.') from exc
    if not all(math.isfinite(number) for number in numbers):
        raise ValueError('Touchstone data must be finite.')
    frequency = [value*units[option[0]] for value in numbers[::width]]
    if (frequency[0] < 0 or not all(math.isfinite(f) for f in frequency)
            or any(b <= a for a, b in zip(frequency, frequency[1:]))):
        raise ValueError('Touchstone frequencies must be finite, nonnegative and strictly increasing.')
    response = []
    for start in range(1, len(numbers), width):
        sample = numbers[start:start+width-1]
        if option[2] == 'ma' and any(value < 0 for value in sample[::2]):
            raise ValueError('Touchstone magnitude must be nonnegative.')
        if option[2] == 'db' and any(value > 6000 for value in sample[::2]):
            raise ValueError('Touchstone magnitude is outside the supported numerical range.')
        x, y = sample[2*pair:2*pair+2]
        value = complex(x, y) if option[2] == 'ri' else cmath.rect(
            x if option[2] == 'ma' else 10**(x/20), math.radians(y))
        if not math.isfinite(abs(value)):
            raise ValueError('Touchstone magnitude is outside the supported numerical range.')
        response.append(value)
    return version, ports, refs[0], frequency, response
