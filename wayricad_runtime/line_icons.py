"""Original 24-unit line artwork shared by menus and native controls."""
PATHS = {
    'run': 'M6 4L20 12 6 20Z',
    'open': 'M3 18V5H10L12 8H21V11M3 19L6 11H22L19 19Z',
    'save': 'M4 4H16L20 8V20H4ZM8 4V10H15V4M8 20V14H16V20',
    'import': 'M12 3V15M7 10L12 15 17 10M4 15V20H20V15',
    'report': 'M4 3H16L20 7V21H4ZM8 16V13M12 16V8M16 16V11',
    'help': 'M21 12A9 9 0 1 1 3 12A9 9 0 1 1 21 12M9 9A3 3 0 1 1 13 12L12 13V14M12 17H12.1',
    'preview': 'M2 12Q12 -2 22 12Q12 26 2 12ZM15 12A3 3 0 1 1 9 12A3 3 0 1 1 15 12',
    'search': 'M16 10A6 6 0 1 1 4 10A6 6 0 1 1 16 10M15 15L21 21',
    'refresh': 'M20 10A8 8 0 0 0 5 8M5 3V8H10M4 14A8 8 0 0 0 19 16M19 21V16H14',
    'settings': 'M3 7H8M12 7H21M8 4V10H12V4ZM3 17H13M17 17H21M13 14V20H17V14Z',
    'clear': 'M3 6H21M9 6V3H15V6M6 6L7 21H17L18 6M10 10V17M14 10V17',
    'cancel': 'M5 5L19 19M19 5L5 19',
    'next': 'M3 12H21M14 5L21 12 14 19',
    'back': 'M21 12H3M10 5L3 12 10 19',
    'validate': 'M4 12L10 18 20 6',
    'select': 'M5 3L20 12 13 13 10 20Z',
    'fit': 'M3 9V3H9M15 3H21V9M21 15V21H15M9 21H3V15',
    'undo': 'M4 9H14Q21 9 21 18M10 3L4 9 10 15',
    'redo': 'M20 9H10Q3 9 3 18M14 3L20 9 14 15',
    'copy': 'M8 8H20V21H8ZM4 16V3H16',
    'probe': 'M19 12A7 7 0 1 1 5 12A7 7 0 1 1 19 12M12 2V8M12 16V22M2 12H8M16 12H22',
    'add': 'M4 12H20M12 4V20',
    'edit': 'M4 20L5 15 17 3 21 7 9 19ZM14 6L18 10',
    'panels': 'M3 4H21V20H3ZM9 4V20M15 4V20',
    'layers': 'M2 8L12 3 22 8 12 13ZM3 12L12 17 21 12M3 16L12 21 21 16',
}
PATHS.update(focus=PATHS['fit'], reset=PATHS['undo'], zoom=PATHS['search'],
             success=PATHS['validate'], error=PATHS['cancel'])


def artwork(role, dark):
    if role not in PATHS:
        return None
    colours = ('#1d639d', '#006e63', '#7545ab', '#b53542', '#975300')
    if dark:
        colours = ('#88cbff', '#62ddc5', '#ceb0ff', '#ff9999', '#ffd599')
    index = next((i for i, group in enumerate((
        'run validate success add refresh', 'report layers probe preview',
        'cancel error clear', 'edit settings undo redo reset'), 1)
        if role in group.split()), 0)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">'
            f'<path d="{PATHS[role]}" fill="none" stroke="{colours[index]}" stroke-width="2" '
            'stroke-linecap="round" stroke-linejoin="round"/></svg>').encode('ascii')
