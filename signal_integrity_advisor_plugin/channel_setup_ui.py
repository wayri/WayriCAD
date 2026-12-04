"""Explicit pad and assumed-model controls for a saved Quick SI channel."""
from copy import deepcopy
from math import isfinite

import wx

from wayricad_runtime.readable_choice import ReadableChoice

_MODELS = {"R": ("Resistor (Ω)", 1.),
           "C": ("Capacitor (pF)", 1e-12),
           "L": ("Inductor (nH)", 1e-9)}


def pad_choice(host, pads, value=""):
    """Expose exact unique REF.PAD labels with their saved net names."""
    choices = list(pads)
    control = ReadableChoice(host, choices=[f"{pad}   ·   {pads[pad]}" for pad in choices])
    control.SetMinSize((1, -1))
    if value in choices:
        control.SetSelection(choices.index(value))
    control.pad_names = choices
    return control


def selected_pad(control):
    selection = control.GetSelection()
    return control.pad_names[selection] if selection != wx.NOT_FOUND else ""


def pad_inventory(terminals):
    from collections import Counter
    counts = Counter(row["label"] for row in terminals)
    return {row["label"]: row["net"] for row in sorted(terminals, key=lambda row: row["label"])
            if counts[row["label"]] == 1}


def _number(text, label, *, optional=False, positive=False):
    if optional and not text.strip():
        return None
    try:
        value = float(text)
    except ValueError:
        value = float("nan")
    if not isfinite(value) or value < 0 or (positive and value == 0):
        constraint = "positive" if positive else "nonnegative"
        raise ValueError(f"{label} must be finite and {constraint}.")
    return value


def _button(host, sizer, label, callback):
    control = wx.Button(host, label=label, style=wx.BU_EXACTFIT)
    control.Bind(wx.EVT_BUTTON, callback)
    sizer.Add(control, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
    return control


def _field(host, grid, label, control):
    grid.Add(wx.StaticText(host, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
    grid.Add(control, 1, wx.EXPAND)
    return control


def _form(dialog):
    layout = wx.BoxSizer(wx.VERTICAL)
    grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=12)
    grid.AddGrowableCol(1)
    layout.Add(grid, 0, wx.EXPAND | wx.ALL, 12)
    return layout, grid


def _finish_dialog(dialog, layout, collect, width):
    actions = dialog.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL)
    layout.Add(actions, 0, wx.ALIGN_RIGHT | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)

    def finish(_event):
        try:
            dialog.result = collect()
        except ValueError as error:
            wx.MessageBox(str(error), dialog.GetTitle(), wx.OK | wx.ICON_WARNING, dialog)
            return
        dialog.EndModal(wx.ID_OK)

    dialog.Bind(wx.EVT_BUTTON, finish, id=wx.ID_OK)
    dialog.SetSizerAndFit(layout)
    dialog.SetMinSize((dialog.FromDIP(width), dialog.GetSize().height))
    dialog.SetSize((max(dialog.GetSize().width, dialog.FromDIP(width)), dialog.GetSize().height))
    dialog.CentreOnParent()
    return dialog.result if dialog.ShowModal() == wx.ID_OK else None


def _edit_component(parent, pads, original):
    kind = original.get("kind", "R")
    with wx.Dialog(parent, title="Series component", style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER) as dialog:
        layout, grid = _form(dialog)
        input_pad = _field(dialog, grid, "Source-facing pad", pad_choice(dialog, pads, original.get("input_pad")))
        output_pad = _field(dialog, grid, "Receiver-facing pad", pad_choice(dialog, pads, original.get("output_pad")))
        model = wx.Choice(dialog, choices=[label for label, _ in _MODELS.values()])
        model.SetSelection(list(_MODELS).index(kind))
        _field(dialog, grid, "Entered model", model)
        initial = original.get("value_si")
        value = _field(dialog, grid, "Value (unit in model)",
                       wx.TextCtrl(dialog, value="" if initial is None else f"{initial / _MODELS[kind][1]:.17g}"))
        esr = _field(dialog, grid, "Optional series resistance (Ω)",
                     wx.TextCtrl(dialog, value="" if original.get("esr_ohm") is None else str(original["esr_ohm"])))
        enabled = wx.CheckBox(dialog, label="Include this component in the channel")
        enabled.SetValue(original.get("enabled", True))
        layout.Add(enabled, 0, wx.LEFT | wx.BOTTOM, 12)

        def collect():
            first, second = selected_pad(input_pad), selected_pad(output_pad)
            if not first or not second or first == second:
                raise ValueError("Choose two distinct saved pads on the same physical component.")
            kind = list(_MODELS)[model.GetSelection()]
            result = dict(input_pad=first, output_pad=second, kind=kind, enabled=enabled.GetValue(),
                          value_si=_number(value.GetValue(), "Component value") * _MODELS[kind][1])
            extra = _number(esr.GetValue(), "Series resistance", optional=True)
            if extra is not None:
                result["esr_ohm"] = extra
            return result

        return _finish_dialog(dialog, layout, collect, 480)


def edit_series(parent, pads, initial, limit):
    rows = deepcopy(initial)
    with wx.Dialog(parent, title="Ordered series components", style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER) as dialog:
        layout = wx.BoxSizer(wx.VERTICAL)
        table = wx.ListCtrl(dialog, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        table.SetMinSize(dialog.FromDIP((600, 195)))
        columns = (("Pad toward source", 135), ("Pad toward receiver", 145),
                   ("Entered model", 145), ("Series R (Ω)", 92), ("Included", 74))
        for index, (label, width) in enumerate(columns):
            table.InsertColumn(index, label, width=dialog.FromDIP(width))
        layout.Add(table, 1, wx.EXPAND | wx.ALL, 12)
        tools = wx.BoxSizer(wx.HORIZONTAL)
        layout.Add(tools, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)

        def update(selection):
            table.DeleteAllItems()
            for index, row in enumerate(rows):
                kind = row["kind"]
                unit = {"R": "Ω", "C": "pF", "L": "nH"}[kind]
                value = row["value_si"] / _MODELS[kind][1]
                table.InsertItem(index, row["input_pad"])
                table.SetItem(index, 1, row["output_pad"])
                table.SetItem(index, 2, f"{kind}  {value:.7g} {unit}")
                table.SetItem(index, 3, f'{row["esr_ohm"]:.7g}' if "esr_ohm" in row else "")
                table.SetItem(index, 4, "Yes" if row.get("enabled", True) else "No")
            if 0 <= selection < len(rows):
                table.Select(selection)
                table.EnsureVisible(selection)
            add.Enable(len(rows) < limit)
            for control in (edit, remove, toggle):
                control.Enable(0 <= selection < len(rows))
            up.Enable(selection > 0)
            down.Enable(0 <= selection < len(rows) - 1)

        def change(existing):
            index = table.GetFirstSelected() if existing else len(rows)
            if index == wx.NOT_FOUND or (not existing and len(rows) >= limit):
                return
            model = _edit_component(dialog, pads, rows[index] if existing else {})
            if model is not None:
                rows[index:index + int(existing)] = [model]
                update(index)

        def drop(_event):
            index = table.GetFirstSelected()
            if index != wx.NOT_FOUND:
                rows.pop(index)
                update(min(index, len(rows) - 1))

        def move(offset):
            index = table.GetFirstSelected()
            other = index + offset
            if 0 <= index < len(rows) and 0 <= other < len(rows):
                rows[index], rows[other] = rows[other], rows[index]
                update(other)

        def flip(_event):
            index = table.GetFirstSelected()
            if index != wx.NOT_FOUND:
                rows[index]["enabled"] = not rows[index].get("enabled", True)
                update(index)

        def row_selected(event):
            index = event.GetIndex()
            for control in (edit, remove, toggle):
                control.Enable(True)
            up.Enable(index > 0)
            down.Enable(index < len(rows) - 1)

        add = _button(dialog, tools, "Add…", lambda _event: change(False))
        edit = _button(dialog, tools, "Edit…", lambda _event: change(True))
        remove = _button(dialog, tools, "Remove", drop)
        toggle = _button(dialog, tools, "Include / exclude", flip)
        up = _button(dialog, tools, "Move up", lambda _event: move(-1))
        down = _button(dialog, tools, "Move down", lambda _event: move(1))
        table.Bind(wx.EVT_LIST_ITEM_SELECTED, row_selected)
        table.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda _event: change(True))
        update(0 if rows else wx.NOT_FOUND)
        return _finish_dialog(dialog, layout, lambda: rows, 640)


def linear_grid(start, stop, count):
    if not 1 <= count <= 4096:
        raise ValueError("Enter 1–4096 frequency samples.")
    if count == 1:
        if start != stop:
            raise ValueError("For one sample, use the same start and stop frequency.")
        return [start]
    if stop <= start:
        raise ValueError("Stop frequency must be higher than start frequency.")
    result = [start + (stop - start) * i / (count - 1) for i in range(count - 1)]
    result.append(stop)
    if any(not isfinite(value) for value in result) or any(a >= b for a, b in zip(result, result[1:])):
        raise ValueError("The requested frequency spacing exceeds numeric precision.")
    return result


def edit_sweep(parent, layers, reference, settings):
    frequencies = settings["frequencies_hz"]
    with wx.Dialog(parent, title="Frequency and model assumptions",
                   style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER) as dialog:
        layout, grid = _form(dialog)
        fields = {}
        for key, label, value in (
            ("start", "Start frequency (MHz)", frequencies[0] / 1e6),
            ("stop", "Stop frequency (MHz)", frequencies[-1] / 1e6),
            ("count", "Linear sweep samples", len(frequencies)),
            ("reference_ohm", "Common port reference (Ω)", settings["reference_ohm"]),
            ("source_ohm", "Optional source resistance (Ω)", settings["source_ohm"]),
            ("load_ohm", "Optional load resistance (Ω)", settings["load_ohm"]),
            ("loss_tangent", "Assumed effective loss tangent", settings["loss_tangent"]),
        ):
            fields[key] = _field(dialog, grid, label, wx.TextCtrl(dialog, value="" if value is None else str(value)))
        choice = ReadableChoice(dialog, choices=layers)
        choice.SetStringSelection(reference)
        _field(dialog, grid, "Saved reference layer", choice)
        help_text = wx.StaticText(dialog, label=("Change sweep fields to generate new linear frequencies. "
                                                "Enter both terminations to calculate loaded transfer. "
                                                "Enter 0 explicitly for lossless dielectric."))
        help_text.Wrap(dialog.FromDIP(430))
        layout.Add(help_text, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        initial = tuple(fields[key].GetValue() for key in ("start", "stop", "count"))

        def collect():
            sweep = tuple(fields[key].GetValue() for key in ("start", "stop", "count"))
            values = frequencies
            if sweep != initial:
                try:
                    count = int(sweep[2])
                except ValueError as error:
                    raise ValueError("Sample count must be a whole number.") from error
                start, stop = (_number(value, label) * 1e6
                               for value, label in zip(sweep, ("Start frequency", "Stop frequency")))
                if not isfinite(start) or not isfinite(stop):
                    raise ValueError("The sweep frequency is too large.")
                values = linear_grid(start, stop, count)
            result = dict(frequencies_hz=values)
            for key, label in (("reference_ohm", "Reference impedance"), ("source_ohm", "Source resistance"),
                               ("load_ohm", "Load resistance"), ("loss_tangent", "Loss tangent")):
                result[key] = _number(fields[key].GetValue(), label, optional=key != "reference_ohm",
                                      positive=key in ("reference_ohm", "load_ohm"))
            if result["loss_tangent"] is not None and result["loss_tangent"] > 1:
                raise ValueError("Loss tangent must be at most 1.")
            if (result["source_ohm"] is None) != (result["load_ohm"] is None):
                raise ValueError("Enter both source and load resistance, or leave both blank.")
            return choice.GetStringSelection() or "Auto", result

        return _finish_dialog(dialog, layout, collect, 490)
