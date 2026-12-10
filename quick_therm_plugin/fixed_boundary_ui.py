"""Native editor for reviewed fixed-temperature board regions."""

import wx
from wayricad_runtime.readable_choice import ReadableChoice

from .fixed_boundaries import EDGE_LABELS, targets


def choices(inventory):
    items = [(label, {'kind': 'edge', 'target': key}) for key, label in EDGE_LABELS.items()]
    items.extend((zone['label'], {'kind': 'zone', 'zone_id': zone['id'], 'layer_id': zone['layer_id']})
                 for zone in inventory.get('fixed_zone_candidates', []))
    return items


def validate_available(rows, inventory):
    selected = targets(rows)
    available = [item for _, item in choices(inventory)]
    for _, row in selected:
        definition = {key: value for key, value in row.items() if key != 'temperature_c'}
        if definition not in available:
            raise ValueError('A saved fixed-temperature copper zone no longer exists on its selected layer.')
    return [row for _, row in selected]


def edit_boundaries(parent, rows, inventory):
    items = choices(inventory)
    definitions = [item for _, item in items]
    states = dict(targets(rows))
    dialog = wx.Dialog(parent, title='Fixed-temperature boundaries', size=(630, 370),
                       style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
    form = wx.BoxSizer(wx.VERTICAL)
    message = wx.StaticText(dialog, label='Choose a board edge or saved copper zone and enter its fixture temperature.')
    form.Add(message, 0, wx.EXPAND | wx.ALL, 12)
    table = wx.ListBox(dialog)
    form.Add(table, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
    controls = wx.BoxSizer(wx.HORIZONTAL)
    target = ReadableChoice(dialog, choices=[label for label, _ in items])
    target.SetSelection(0)
    temperature = wx.TextCtrl(dialog, value='20', size=(72, -1))
    update = wx.Button(dialog, label='Set temperature')
    remove = wx.Button(dialog, label='Remove')
    controls.Add(target, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
    controls.Add(wx.StaticText(dialog, label='°C'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
    controls.Add(temperature, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
    controls.Add(update, 0, wx.RIGHT, 6)
    controls.Add(remove, 0)
    form.Add(controls, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
    buttons = dialog.CreateSeparatedButtonSizer(wx.OK | wx.CANCEL)
    form.Add(buttons, 0, wx.EXPAND | wx.ALL, 12)

    def refresh(selected=None):
        texts = []
        for row in states.values():
            definition = {key: value for key, value in row.items() if key != 'temperature_c'}
            label = items[definitions.index(definition)][0] if definition in definitions else 'Unavailable saved zone'
            texts.append(f"{label} · {row['temperature_c']:g} °C")
        table.Set(texts)
        if selected in states:
            table.SetSelection(list(states).index(selected))

    def set_temperature(event):
        try:
            row = {**definitions[target.GetSelection()], 'temperature_c': float(temperature.GetValue())}
            key, normalized = targets([row])[0]
        except ValueError as error:
            wx.MessageBox(str(error), 'Fixed-temperature boundary', wx.OK | wx.ICON_WARNING, dialog)
            return
        states[key] = normalized
        refresh(key)

    def table_selection(event):
        row = list(states.values())[event.GetSelection()]
        definition = {key: value for key, value in row.items() if key != 'temperature_c'}
        if definition in definitions:
            target.SetSelection(definitions.index(definition))
            temperature.ChangeValue(f"{row['temperature_c']:g}")

    def remove_row(event):
        selected = table.GetSelection()
        if selected != wx.NOT_FOUND:
            del states[list(states)[selected]]
            refresh()

    def accept(event):
        try:
            validate_available(list(states.values()), inventory)
        except ValueError as error:
            wx.MessageBox(str(error), 'Fixed-temperature boundary', wx.OK | wx.ICON_WARNING, dialog)
        else:
            dialog.EndModal(wx.ID_OK)

    update.Bind(wx.EVT_BUTTON, set_temperature)
    remove.Bind(wx.EVT_BUTTON, remove_row)
    table.Bind(wx.EVT_LISTBOX, table_selection)
    dialog.Bind(wx.EVT_BUTTON, accept, id=wx.ID_OK)
    dialog.SetSizer(form)
    refresh()
    try:
        return validate_available(list(states.values()), inventory) if dialog.ShowModal() == wx.ID_OK else None
    finally:
        dialog.Destroy()
