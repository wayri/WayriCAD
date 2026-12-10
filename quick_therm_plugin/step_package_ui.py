"""Reviewed native STEP package input editor."""

import hashlib
from pathlib import Path

import wx
from wayricad_runtime.readable_choice import ReadableChoice

from .step_packages import _FACES, _MAX_BYTES, normalize_models


def edit_step_packages(parent, models, refs, project):
    states = normalize_models(models)
    dialog = wx.Dialog(parent, title='STEP package conduction', size=(660, 645),
                       style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
    form = wx.BoxSizer(wx.VERTICAL)
    note = wx.StaticText(dialog, label=(
        'Power heats the solid uniformly. Choose the planar face that conducts to the PCB. '
        'The steady result gives peak body temperature. Use Lead / solder contacts for individual '
        'pins or balls. The package face supplies their common temperature node.'))
    note.Wrap(535)
    form.Add(note,0,wx.EXPAND|wx.ALL,12)
    table = wx.ListBox(dialog)
    form.Add(table,1,wx.EXPAND|wx.LEFT|wx.RIGHT,12)
    fields = wx.FlexGridSizer(cols=2, vgap=6, hgap=10)
    fields.AddGrowableCol(1)
    ref = ReadableChoice(dialog, choices=sorted(set(refs)))
    if refs:
        ref.SetSelection(0)
    file = wx.FilePickerCtrl(dialog, wildcard='STEP solids (*.step;*.stp)|*.step;*.stp',
                            style=wx.FLP_OPEN | wx.FLP_FILE_MUST_EXIST | wx.FLP_USE_TEXTCTRL)
    file.SetInitialDirectory(str(Path(project).parent))
    face = ReadableChoice(dialog, choices=list(_FACES))
    face.SetStringSelection('min_z')
    controls = {
        'contact_pad_number': wx.TextCtrl(dialog),
        'conductivity_w_m_k': wx.TextCtrl(dialog),
        'contact_r_k_per_w': wx.TextCtrl(dialog),
        'mesh_mm': wx.TextCtrl(dialog),
    }
    mode = ReadableChoice(dialog, choices=['Single PCB pad', 'Lead / solder paths and adhesive'])
    mode.SetSelection(0)
    adhesive = wx.CheckBox(dialog, label='Include a bonded adhesive patch')
    adhesive_inputs = {key: wx.TextCtrl(dialog) for key in
                       ('width_mm', 'height_mm', 'thickness_mm', 'conductivity_w_m_k')}

    def add_field(label, control):
        caption = wx.StaticText(dialog, label=label)
        fields.Add(caption, 0, wx.ALIGN_CENTER_VERTICAL)
        fields.Add(control, 1, wx.EXPAND)
        return caption, control

    add_field('Component', ref)
    add_field('STEP solid', file)
    add_field('STEP local contact face', face)
    add_field('Body conductivity W/(m K)', controls['conductivity_w_m_k'])
    add_field('Target mesh size mm', controls['mesh_mm'])
    add_field('Heat paths to board', mode)
    single_fields = [add_field('PCB contact pad number', controls['contact_pad_number']),
                     add_field('Contact resistance K/W', controls['contact_r_k_per_w'])]
    adhesive_toggle = add_field('Optional underfill', adhesive)
    bond_fields = [add_field(label, adhesive_inputs[key]) for key, label in (
        ('width_mm', 'Bond width along board X (mm)'),
        ('height_mm', 'Bond height along board Y (mm)'),
        ('thickness_mm', 'Bond thickness (mm)'),
        ('conductivity_w_m_k', 'Effective bond conductivity W/(m K)'))]
    form.Add(fields,0,wx.EXPAND|wx.ALL,12)
    hint = wx.StaticText(dialog, label=(
        'The rectangle is centered at the saved footprint origin. The solver removes pads and holes '
        'from the bonded area. Include interface effects in the effective conductivity. '
        'Use a patch only where adhesive is present.'))
    hint.Wrap(570)
    form.Add(hint,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,12)

    def show_contacts(event=None):
        physical = mode.GetSelection() == 1
        bonded = physical and adhesive.GetValue()
        for caption, control in single_fields:
            caption.Show(not physical)
            control.Show(not physical)
        for child in adhesive_toggle:
            child.Show(physical)
        for caption, control in bond_fields:
            caption.Show(bonded)
            control.Show(bonded)
        hint.Show(bonded)
        dialog.Layout()

    mode.Bind(wx.EVT_CHOICE, show_contacts)
    adhesive.Bind(wx.EVT_CHECKBOX, show_contacts)
    actions = wx.BoxSizer(wx.HORIZONTAL)
    save = wx.Button(dialog,label='Set package')
    remove = wx.Button(dialog,label='Remove')
    actions.Add(save,0,wx.RIGHT,8)
    actions.Add(remove,0)
    form.Add(actions,0,wx.LEFT|wx.RIGHT|wx.BOTTOM,12)
    form.Add(dialog.CreateSeparatedButtonSizer(wx.OK|wx.CANCEL),0,wx.EXPAND|wx.ALL,12)

    def refresh():
        choices = []
        for reference, row in states.items():
            if row.get('contact_mode') == 'physical':
                contact = 'physical paths' + (' · adhesive' if 'adhesive' in row else '')
            else:
                contact = 'pad ' + row['contact_pad_number']
            choices.append(f"{reference} · {Path(row['file']).name} · {contact}")
        table.Set(choices)

    def set_package(event):
        try:
            source = Path(file.GetPath()).expanduser().resolve()
            with source.open('rb') as stream:
                contents = stream.read(_MAX_BYTES+1)
            if len(contents)>_MAX_BYTES:
                raise ValueError('STEP file exceeds the 12 MiB import limit.')
            row = {key: float(controls[key].GetValue()) for key in ('conductivity_w_m_k', 'mesh_mm')}
            if mode.GetSelection() == 1:
                row['contact_mode'] = 'physical'
                if adhesive.GetValue():
                    row['adhesive'] = {key: float(entry.GetValue()) for key, entry in adhesive_inputs.items()}
            else:
                row['contact_pad_number'] = controls['contact_pad_number'].GetValue().strip()
                row['contact_r_k_per_w'] = float(controls['contact_r_k_per_w'].GetValue())
            row.update(file=str(source),sha256=hashlib.sha256(contents).hexdigest(),
                       contact_face=face.GetStringSelection())
            normalized = normalize_models({**states,ref.GetStringSelection():row})
        except (OSError,ValueError) as error:
            wx.MessageBox(str(error),'STEP package definition',wx.OK|wx.ICON_WARNING,dialog)
        else:
            states.update(normalized)
            refresh()

    def select_package(event):
        reference,row=list(states.items())[event.GetSelection()]
        ref.SetStringSelection(reference)
        file.SetPath(row['file'])
        face.SetStringSelection(row['contact_face'])
        for key,control in controls.items():
            control.SetValue(str(row.get(key, '')))
        mode.SetSelection(1 if row.get('contact_mode') == 'physical' else 0)
        adhesive.SetValue('adhesive' in row)
        for key, control in adhesive_inputs.items():
            control.SetValue(str(row.get('adhesive', {}).get(key, '')))
        show_contacts()

    def remove_package(event):
        selected = table.GetSelection()
        if selected != wx.NOT_FOUND:
            del states[list(states)[selected]]
            refresh()

    save.Bind(wx.EVT_BUTTON,set_package)
    remove.Bind(wx.EVT_BUTTON,remove_package)
    table.Bind(wx.EVT_LISTBOX,select_package)
    dialog.SetSizer(form)
    refresh()
    show_contacts()
    try:
        return states if dialog.ShowModal()==wx.ID_OK else None
    finally:
        dialog.Destroy()
