# plugin_dialog_v2.py 
"""
WayriCAD Pin Extractor modeless workspace

@author - Wayri (Yawar)
@version - 2.0.0
@date - 2025

Enhanced GUI with:
- Signal flow analysis
- IC signal chart generation
- SVG diagram export
- Power net grouping
- Improved filtering

THIS PLUGIN IS PROVIDED AS IS WITHOUT ANY GUARANTEE OR WARRANTY.
"""

import wx
from wayricad_runtime.readable_choice import ReadableComboBox
from wayricad_runtime.ipc import selected_footprints
import wx.html as wxhtml
import pcbnew
import csv
from io import StringIO
import os
import re
from urllib.parse import unquote

# Import core modules
try:
    from .native_visual import NativeSvgPreview
    from .core.data_extractor import DataExtractor
    from .core.signal_flow import SignalFlowAnalyzer
    from .core.formatters import get_formatter, MarkdownFormatter, CSVFormatter
    from .core.diagram_generator import SVGDiagramGenerator
    from .core.power_tree import PowerTreeAnalyzer, generate_power_tree_svg
    from .core.schematic_graph import SchematicGraphParser
    from .core.controller_connector_mapper import (
        ACTIVE_RULE_EXAMPLES,
        DEFAULT_PASSIVE_RULE_TEXT,
        ControllerConnectorMapper,
        parse_traversal_rules,
        rows_to_markdown,
    )
    from .help_utils import open_help
    from .core.bringup_packager import collect_bringup_rows, markdown as bringup_markdown, c_header as bringup_c_header
    from .core.connector_report import common_net_rows, render_connector_report
    from .core.interface_diagram import render_interface_svg, render_interface_html, interface_net_rows
except ImportError:
    # Fallback for direct execution
    from native_visual import NativeSvgPreview
    from core.data_extractor import DataExtractor
    from core.signal_flow import SignalFlowAnalyzer
    from core.formatters import get_formatter, MarkdownFormatter, CSVFormatter
    from core.diagram_generator import SVGDiagramGenerator
    from core.power_tree import PowerTreeAnalyzer, generate_power_tree_svg
    from core.schematic_graph import SchematicGraphParser
    from core.controller_connector_mapper import (
        ACTIVE_RULE_EXAMPLES,
        DEFAULT_PASSIVE_RULE_TEXT,
        ControllerConnectorMapper,
        parse_traversal_rules,
        rows_to_markdown,
    )
    from help_utils import open_help
    from core.bringup_packager import collect_bringup_rows, markdown as bringup_markdown, c_header as bringup_c_header
    from core.connector_report import common_net_rows, render_connector_report
    from core.interface_diagram import render_interface_svg, render_interface_html, interface_net_rows


class PluginDialogV2(wx.Frame):
    """
    Focused wxPython workspace for selection, extraction, and visualization.
    """

    def __init__(self, parent, initial_selected_footprints):
        super(PluginDialogV2, self).__init__(
            parent,
            title="WayriCAD Pin Extractor",
            size=(1120, 760),
            style=wx.DEFAULT_FRAME_STYLE | wx.RESIZE_BORDER,
        )
        self.SetIcon(wx.Icon(os.path.join(os.path.dirname(__file__), "resources", "icon-48.png"), wx.BITMAP_TYPE_PNG))
        
        self.board = pcbnew.GetBoard()
        from wayricad_runtime.context import LaunchContext
        self._origin_context = LaunchContext.capture()
        self._connector_initial_refs = [str(fp.GetReference()) for fp in initial_selected_footprints]
        self.extractor = DataExtractor(self.board)
        self.analyzer = SignalFlowAnalyzer(self.extractor)
        self.diagram_gen = SVGDiagramGenerator()
        
        self.current_display_footprints = []
        self.preview_footprints = []
        self.preview_data = {}
        self.preview_rows = []
        self.preview_html = ""
        self.endpoint_rows = []
        self.controller_map_rows = []
        self.sf_rows = []
        self.ic_rows = []
        self.current_diagram_svg = ""
        self.current_diagram_html = ""
        self.current_ic_svg = ""
        self.power_tree_result = {"nodes": [], "edges": [], "issues": [], "roots": []}
        self.current_power_tree_svg = ""
        self.all_refs = sorted([fp.GetReference() for fp in self.extractor.footprints], 
                               key=DataExtractor.natural_sort_key)
        self.all_ics = [r for r in self.all_refs if r.startswith('U')]
        
        # Auto-refresh timer for detecting new selections
        self.auto_refresh_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.OnAutoRefreshTimer, self.auto_refresh_timer)
        self.last_known_selection = set()  # Track what we've already added
        
        self._pin_review = None
        self.InitUI()
        if getattr(pcbnew, "_wayricad_ipc", False):
            from .pin_review_sync import PinReviewSync
            self._pin_review = PinReviewSync(self, self.board.GetFileName(), self._origin_context)
        self._update_footprint_list_display(initial_selected_footprints)
        self.auto_refresh_timer.Start(500)
        
        # Initialize last known selection with initial footprints
        self.last_known_selection = {fp.GetReference() for fp in initial_selected_footprints}
        
        self.Centre()
        self.Bind(wx.EVT_CLOSE, self.OnClose)

    def InitUI(self):
        """Initialize the user interface with notebook tabs."""
        panel = wx.Panel(self)
        main_sizer = wx.BoxSizer(wx.VERTICAL)
        
        # Create notebook for tabs
        self.notebook = wx.Notebook(panel)
        
        # Keep the original extraction workflow first and separate visualization tasks.
        self.extract_panel = self._create_extract_tab()
        self.notebook.AddPage(self.extract_panel, "1  Extract Pins")

        self.connector_panel = self._create_connector_tab()
        self.notebook.AddPage(self.connector_panel, "Connector Preview")

        try:
            from .connector_tools_ui import ConnectorToolsPanel
        except ImportError:
            from connector_tools_ui import ConnectorToolsPanel
        self.connector_tools = ConnectorToolsPanel(self.notebook, self.board, self._connector_initial_refs)
        self.notebook.AddPage(self.connector_tools, "Connector tools")

        self.endpoint_trace_panel = self._create_endpoint_trace_tab()
        self.notebook.AddPage(self.endpoint_trace_panel, "2  Endpoint Trace")

        self.controller_map_panel = self._create_controller_map_tab()
        self.notebook.AddPage(self.controller_map_panel, "3  Controller Map")

        # Tab 4: Signal Flow
        self.signal_flow_panel = self._create_signal_flow_tab()
        self.notebook.AddPage(self.signal_flow_panel, "4  Signal Flow")
        
        # Tab 5: IC Signal Chart
        self.ic_chart_panel = self._create_ic_chart_tab()
        self.notebook.AddPage(self.ic_chart_panel, "5  IC Signal Chart")
        
        # Tab 6: Diagrams
        self.diagram_panel = self._create_diagram_tab()
        self.notebook.AddPage(self.diagram_panel, "6  Block Diagrams")

        self.power_tree_panel = self._create_power_tree_tab()
        self.notebook.AddPage(self.power_tree_panel, "7  Power Tree & Net Rules")

        self.bringup_panel = self._create_bringup_tab()
        self.notebook.AddPage(self.bringup_panel, "8  Programming & Bring-Up")
        
        main_sizer.Add(self.notebook, 1, wx.EXPAND | wx.ALL, 5)
        
        # Status bar
        status_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.status_text = wx.StaticText(panel, label="Ready.")
        status_sizer.Add(self.status_text, 1, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 5)
        
        self.progress_bar = wx.Gauge(panel, range=100, size=(200, 20))
        self.progress_bar.Hide()
        status_sizer.Add(self.progress_bar, 0, wx.ALL, 5)
        
        main_sizer.Add(status_sizer, 0, wx.EXPAND | wx.ALL, 2)
        
        # Bottom buttons
        button_sizer = wx.BoxSizer(wx.HORIZONTAL)
        
        help_btn = wx.Button(panel, label="Help")
        help_btn.Bind(wx.EVT_BUTTON, self.OnHelp)
        button_sizer.Add(help_btn, 0, wx.ALL, 5)
        
        button_sizer.AddStretchSpacer()
        
        close_btn = wx.Button(panel, label="Close")
        close_btn.Bind(wx.EVT_BUTTON, self.OnClose)
        button_sizer.Add(close_btn, 0, wx.ALL, 5)
        
        main_sizer.Add(button_sizer, 0, wx.EXPAND | wx.ALL, 5)
        
        panel.SetSizer(main_sizer)
        from wayricad_runtime.layout import install_accessibility
        self._wayri_workspace = True
        install_accessibility(self)

    def _create_bringup_tab(self):
        panel = wx.Panel(self.notebook)
        root = wx.BoxSizer(wx.VERTICAL)
        intro = wx.StaticText(panel, label="Detect SWD, JTAG, UART, reset, boot-strap, reference-voltage, power, and ground pins from the reviewed extraction rows.")
        root.Add(intro, 0, wx.EXPAND | wx.ALL, 10)
        controls = wx.BoxSizer(wx.HORIZONTAL)
        controls.Add(wx.StaticText(panel, label="Component/connector refs"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.bringup_refs = wx.TextCtrl(panel, value="J*,U*")
        controls.Add(self.bringup_refs, 1, wx.RIGHT, 8)
        preview = wx.Button(panel, label="Build bring-up preview")
        preview.Bind(wx.EVT_BUTTON, self.OnBringupPreview)
        controls.Add(preview)
        root.Add(controls, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.bringup_table = wx.ListCtrl(panel, style=wx.LC_REPORT)
        for index, (name, width) in enumerate((("Interface", 120), ("Reference", 100), ("Pin", 70), ("Net", 220), ("Function", 180), ("Direction", 110), ("Review note", 360))):
            self.bringup_table.InsertColumn(index, name, width=width)
        self.bringup_table.Bind(wx.EVT_LIST_COL_CLICK, self.OnBringupSort)
        root.Add(self.bringup_table, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
        actions = wx.BoxSizer(wx.HORIZONTAL)
        for label, handler in (("Export Markdown", self.OnBringupMarkdown), ("Export C Header", self.OnBringupHeader)):
            button = wx.Button(panel, label=label); button.Bind(wx.EVT_BUTTON, handler); actions.Add(button, 0, wx.RIGHT, 8)
        root.Add(actions, 0, wx.ALL, 10)
        self.bringup_rows = []
        panel.SetSizer(root)
        return panel

    def OnBringupSort(self, event):
        column = event.GetColumn()
        rows = [[self.bringup_table.GetItemText(row, col) for col in range(self.bringup_table.GetColumnCount())] for row in range(self.bringup_table.GetItemCount())]
        rows.sort(key=lambda row: row[column].casefold())
        self.bringup_table.DeleteAllItems()
        for row in rows:
            index = self.bringup_table.InsertItem(self.bringup_table.GetItemCount(), row[0])
            for col, value in enumerate(row[1:], 1): self.bringup_table.SetItem(index, col, value)

    def _board_pin_rows(self):
        rows = []
        for footprint in self.extractor.footprints:
            reference, value = footprint.GetReference(), footprint.GetValue()
            for pad in footprint.Pads():
                rows.append({"reference": reference, "value": value, "pin": str(pad.GetNumber()), "net": str(pad.GetNetname()), "function": str(pad.GetPinFunction()) if hasattr(pad, "GetPinFunction") else str(pad.GetNetname())})
        return rows

    def OnBringupPreview(self, _event):
        self.bringup_rows = collect_bringup_rows(self._board_pin_rows(), self.bringup_refs.GetValue())
        self.bringup_table.DeleteAllItems()
        for row in self.bringup_rows:
            values = (row.interface, row.reference, row.pin, row.net, row.function, row.direction, row.note)
            index = self.bringup_table.InsertItem(self.bringup_table.GetItemCount(), values[0])
            for column, value in enumerate(values[1:], 1): self.bringup_table.SetItem(index, column, value)
        self.status_text.SetLabel(f"Programming/bring-up preview: {len(self.bringup_rows)} relevant pins.")

    def _save_bringup(self, title, wildcard, content):
        if not self.bringup_rows:
            wx.MessageBox("Build the bring-up preview first.", title, wx.OK | wx.ICON_INFORMATION); return
        with wx.FileDialog(self, title, wildcard=wildcard, style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                with open(dialog.GetPath(), "w", encoding="utf-8", newline="") as handle: handle.write(content)

    def OnBringupMarkdown(self, _event):
        self._save_bringup("Export bring-up Markdown", "Markdown (*.md)|*.md", bringup_markdown(self.bringup_rows))

    def OnBringupHeader(self, _event):
        self._save_bringup("Export firmware pin header", "C Header (*.h)|*.h", bringup_c_header(self.bringup_rows))

    def _create_extract_tab(self):
        """Create the selection-aware extraction workspace."""
        panel = wx.Panel(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        intro = wx.StaticText(
            panel,
            label="Select components on the PCB, enter wildcard filters, or combine both. "
                  "Preview the exact pin rows before exporting.",
        )
        sizer.Add(intro, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 10)

        source_box = wx.StaticBoxSizer(wx.StaticBox(panel, label="1. Choose components"), wx.VERTICAL)
        source_row = wx.BoxSizer(wx.VERTICAL)
        self.source_mode = wx.RadioBox(
            source_box.GetStaticBox(),
            label="Use",
            choices=("PCB selection", "Wildcard filters", "Selection + filters"),
            majorDimension=3,
            style=wx.RA_SPECIFY_COLS,
        )
        self.source_mode.SetSelection(2)
        self.source_mode.SetToolTip("Combined mode exports the union of the live PCB selection and wildcard matches.")
        self.source_mode.Bind(wx.EVT_RADIOBOX, self.InvalidatePreview)
        source_row.Add(self.source_mode, 0, wx.EXPAND | wx.BOTTOM, 6)

        selection_box = wx.BoxSizer(wx.VERTICAL)
        live_row = wx.BoxSizer(wx.HORIZONTAL)
        self.auto_refresh_cb = wx.CheckBox(source_box.GetStaticBox(), label="Follow PCB selection")
        self.auto_refresh_cb.SetValue(True)
        self.auto_refresh_cb.SetToolTip("Keep this window open and click footprints in PCB Editor to add them here.")
        self.auto_refresh_cb.Bind(wx.EVT_CHECKBOX, self.OnAutoRefreshToggle)
        live_row.Add(self.auto_refresh_cb, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.auto_status = wx.StaticText(source_box.GetStaticBox(), label="Live")
        self.auto_status.SetForegroundColour(wx.Colour(31, 122, 78))
        live_row.Add(self.auto_status, 0, wx.ALIGN_CENTER_VERTICAL)
        selection_box.Add(live_row, 0, wx.BOTTOM, 4)

        selection_buttons = wx.BoxSizer(wx.HORIZONTAL)
        refresh_btn = wx.Button(source_box.GetStaticBox(), label="Refresh from PCB")
        refresh_btn.SetMinSize(self.FromDIP((160,30)))
        refresh_btn.Bind(wx.EVT_BUTTON, self.OnRefreshSelection)
        selection_buttons.Add(refresh_btn, 0, wx.RIGHT, 6)
        remove_btn = wx.Button(source_box.GetStaticBox(), label="Remove")
        remove_btn.SetMinSize(self.FromDIP((110,30)))
        remove_btn.Bind(wx.EVT_BUTTON, self.OnRemoveSelectedFromList)
        selection_buttons.Add(remove_btn, 0, wx.RIGHT, 6)
        clear_btn = wx.Button(source_box.GetStaticBox(), label="Clear")
        clear_btn.SetMinSize(self.FromDIP((100,30)))
        clear_btn.Bind(wx.EVT_BUTTON, self.OnClearList)
        selection_buttons.Add(clear_btn, 0)
        selection_box.Add(selection_buttons, 0)
        source_row.Add(selection_box, 0, wx.EXPAND)
        source_box.Add(source_row, 0, wx.EXPAND | wx.ALL, 6)

        content_row = wx.BoxSizer(wx.HORIZONTAL)
        selected_box = wx.StaticBoxSizer(wx.StaticBox(source_box.GetStaticBox(), label="Selection basket"), wx.VERTICAL)
        self.footprint_list_ctrl = wx.ListCtrl(selected_box.GetStaticBox(), size=(310, 145), style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.footprint_list_ctrl.InsertColumn(0, "Reference", width=90)
        self.footprint_list_ctrl.InsertColumn(1, "Value", width=190)
        self.footprint_list_ctrl.Bind(wx.EVT_LIST_ITEM_SELECTED, self.OnListItemSelected)
        selected_box.Add(self.footprint_list_ctrl, 1, wx.EXPAND | wx.ALL, 4)
        self.details_text = wx.TextCtrl(selected_box.GetStaticBox(), size=(-1, 58), style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.details_text.SetHint("Select a basket row to inspect and locate it on the PCB.")
        selected_box.Add(self.details_text, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        content_row.Add(selected_box, 1, wx.EXPAND | wx.RIGHT, 8)

        filter_box = wx.StaticBoxSizer(wx.StaticBox(source_box.GetStaticBox(), label="Wildcard filters (* and ?)"), wx.VERTICAL)
        grid = wx.FlexGridSizer(3, 2, 5, 8)
        grid.AddGrowableCol(1)
        grid.Add(wx.StaticText(filter_box.GetStaticBox(), label="References"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.ref_filter = wx.TextCtrl(filter_box.GetStaticBox())
        self.ref_filter.SetValue("J*")
        self.ref_filter.SetToolTip("Comma-separated patterns, for example J*, U1, U2, P?.")
        self.ref_filter.Bind(wx.EVT_TEXT, self.InvalidatePreview)
        grid.Add(self.ref_filter, 1, wx.EXPAND)
        grid.Add(wx.StaticText(filter_box.GetStaticBox(), label="Net names"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.net_filter_ctrl = ReadableComboBox(filter_box.GetStaticBox(), choices=sorted(self.extractor.all_nets)[:100])
        self.net_filter_ctrl.SetToolTip("Optional. Comma-separated wildcard patterns, for example CAN_*, 28V*.")
        self.net_filter_ctrl.Bind(wx.EVT_TEXT, self.InvalidatePreview)
        grid.Add(self.net_filter_ctrl, 1, wx.EXPAND)
        grid.Add(wx.StaticText(filter_box.GetStaticBox(), label="Component value"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.value_filter_ctrl = ReadableComboBox(filter_box.GetStaticBox(), choices=sorted(set(fp.GetValue() for fp in self.extractor.footprints)))
        self.value_filter_ctrl.SetToolTip("Optional wildcard filter for component values.")
        self.value_filter_ctrl.Bind(wx.EVT_TEXT, self.InvalidatePreview)
        grid.Add(self.value_filter_ctrl, 1, wx.EXPAND)
        filter_box.Add(grid, 1, wx.EXPAND | wx.ALL, 5)
        preset = wx.Button(filter_box.GetStaticBox(), label="Use connector preset (J*)")
        preset.Bind(wx.EVT_BUTTON, self.OnConnectorPreset)
        filter_box.Add(preset, 0, wx.LEFT | wx.BOTTOM, 5)
        content_row.Add(filter_box, 1, wx.EXPAND)
        source_box.Add(content_row, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        sizer.Add(source_box, 0, wx.EXPAND | wx.ALL, 8)

        preview_box = wx.StaticBoxSizer(wx.StaticBox(panel, label="2. Review extracted pins"), wx.VERTICAL)
        options_sizer = wx.FlexGridSizer(cols=3, vgap=6, hgap=10)
        self.ignore_unconnected_cb = wx.CheckBox(preview_box.GetStaticBox(), label="Hide unconnected")
        self.ignore_power_cb = wx.CheckBox(preview_box.GetStaticBox(), label="Hide power and ground")
        self.sort_by_type_cb = wx.CheckBox(preview_box.GetStaticBox(), label="Group by net type")
        self.highlight_nets_cb = wx.CheckBox(preview_box.GetStaticBox(), label="Highlight nets in Markdown")
        for control in (self.ignore_unconnected_cb, self.ignore_power_cb, self.sort_by_type_cb, self.highlight_nets_cb):
            options_sizer.Add(control, 0, wx.RIGHT, 14)
            control.Bind(wx.EVT_CHECKBOX, self.InvalidatePreview)
        preview_button = wx.Button(preview_box.GetStaticBox(), label="Preview Extraction")
        preview_button.SetMinSize(self.FromDIP((190,32)))
        preview_button.Bind(wx.EVT_BUTTON, self.OnPreviewExtraction)
        options_sizer.Add(preview_button, 0)
        preview_box.Add(options_sizer, 0, wx.EXPAND | wx.ALL, 5)

        net_action_sizer = wx.WrapSizer(wx.HORIZONTAL)
        net_action_sizer.Add(wx.StaticText(preview_box.GetStaticBox(), label="PCB net:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
        self.net_action_combo = ReadableComboBox(
            preview_box.GetStaticBox(),
            choices=sorted(self.extractor.all_nets, key=DataExtractor.natural_sort_key),
            style=wx.CB_DROPDOWN,
        )
        self.net_action_combo.SetToolTip("Choose any board net to highlight or select its routed copper.")
        self.net_action_combo.SetMinSize((230, -1))
        net_action_sizer.Add(self.net_action_combo, 0, wx.RIGHT, 6)
        highlight_net_btn = wx.Button(preview_box.GetStaticBox(), label="Highlight Net")
        highlight_net_btn.Bind(wx.EVT_BUTTON, self.OnHighlightChosenNet)
        net_action_sizer.Add(highlight_net_btn, 0, wx.RIGHT, 6)
        select_net_btn = wx.Button(preview_box.GetStaticBox(), label="Select Copper")
        select_net_btn.Bind(wx.EVT_BUTTON, self.OnSelectChosenNet)
        net_action_sizer.Add(select_net_btn, 0, wx.RIGHT, 6)
        clear_net_btn = wx.Button(preview_box.GetStaticBox(), label="Clear Highlight")
        clear_net_btn.Bind(wx.EVT_BUTTON, self.OnClearNetHighlight)
        net_action_sizer.Add(clear_net_btn, 0)
        preview_box.Add(net_action_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 5)

        self.pin_preview = wx.ListCtrl(preview_box.GetStaticBox(), style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for index, (label, width) in enumerate((("Reference", 90), ("Value", 150), ("Pad", 65), ("Function", 130), ("Net", 230), ("Type", 85))):
            self.pin_preview.InsertColumn(index, label, width=width)
        self.pin_preview.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.OnPreviewRowActivated)
        preview_box.Add(self.pin_preview, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)
        self.preview_summary = wx.StaticText(preview_box.GetStaticBox(), label="No preview yet. The PCB has not been changed.")
        preview_box.Add(self.preview_summary, 0, wx.ALL, 5)
        sizer.Add(preview_box, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        export_sizer = wx.BoxSizer(wx.HORIZONTAL)
        export_sizer.Add(wx.StaticText(panel, label="3. Export the reviewed rows"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 10)
        self.export_selected_btn = wx.Button(panel, label="Export Preview...")
        self.export_selected_btn.Bind(wx.EVT_BUTTON, self.OnExportPreview)
        self.export_selected_btn.Enable(False)
        export_sizer.Add(self.export_selected_btn, 0, wx.RIGHT, 6)
        connector_btn = wx.Button(panel, label="View connector tables")
        connector_btn.Bind(wx.EVT_BUTTON, self.OnViewConnectorTables)
        export_sizer.Add(connector_btn, 0, wx.RIGHT, 6)
        interface_btn = wx.Button(panel, label="Build pin-to-pin diagram")
        interface_btn.Bind(wx.EVT_BUTTON, self.OnUseExtractionForInterfaceDiagram)
        export_sizer.Add(interface_btn, 0, wx.RIGHT, 6)
        export_nets_btn = wx.Button(panel, label="Export Unique Nets...")
        export_nets_btn.Bind(wx.EVT_BUTTON, self.OnExtractUniqueNets)
        export_sizer.Add(export_nets_btn, 0)
        sizer.Add(export_sizer, 0, wx.EXPAND | wx.ALL, 10)

        panel.SetSizer(sizer)
        return panel

    def _create_connector_tab(self):
        """Show the reviewed pins and shared nets in an embedded visual report."""
        panel = wx.Panel(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self.connector_summary = wx.StaticText(panel, label="Preview pins on the Extract Pins tab to populate this view.")
        sizer.Add(self.connector_summary, 0, wx.EXPAND | wx.ALL, 10)
        self.connector_webview = wxhtml.HtmlWindow(panel, style=wx.BORDER_SIMPLE)
        self.connector_webview.SetPage('<h2>Connector preview</h2><p>Preview extraction to show pins and shared nets.</p>')
        sizer.Add(self.connector_webview, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        panel.SetSizer(sizer)
        return panel

    def _create_endpoint_trace_tab(self):
        """Create wildcard label-to-component endpoint tracing workspace."""
        panel = wx.Panel(self.notebook)
        root = wx.BoxSizer(wx.VERTICAL)

        intro = wx.StaticText(
            panel,
            label="Resolve matching net labels to selected IC/connector pins through approved series components.",
        )
        root.Add(intro, 0, wx.EXPAND | wx.ALL, 10)

        criteria = wx.StaticBoxSizer(wx.StaticBox(panel, label="Trace criteria"), wx.VERTICAL)
        grid = wx.FlexGridSizer(2, 4, 6, 10)
        grid.AddGrowableCol(1)
        grid.AddGrowableCol(3)
        grid.Add(wx.StaticText(criteria.GetStaticBox(), label="Net / label wildcards"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.endpoint_net_patterns = wx.TextCtrl(criteria.GetStaticBox(), value="*TM")
        self.endpoint_net_patterns.SetToolTip("Comma-separated net wildcards, for example *TM, *_TD, DEMO_CTRL_*.")
        grid.Add(self.endpoint_net_patterns, 1, wx.EXPAND)
        grid.Add(wx.StaticText(criteria.GetStaticBox(), label="Resolve endpoint refs"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.endpoint_ref_patterns = wx.TextCtrl(criteria.GetStaticBox(), value="U*,J*")
        self.endpoint_ref_patterns.SetToolTip("Exact references or wildcards, for example U1,U2 or J1,U1.")
        grid.Add(self.endpoint_ref_patterns, 1, wx.EXPAND)
        grid.Add(wx.StaticText(criteria.GetStaticBox(), label="Trace through refs"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.endpoint_pass_patterns = wx.TextCtrl(criteria.GetStaticBox(), value="R*,L*,FB*,F*,C*,JP*,JMP*")
        self.endpoint_pass_patterns.SetToolTip("Only these references and NetTie_Path parts may be crossed between nets.")
        grid.Add(self.endpoint_pass_patterns, 1, wx.EXPAND)
        grid.Add(wx.StaticText(criteria.GetStaticBox(), label="Maximum graph hops"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.endpoint_max_hops = wx.SpinCtrl(criteria.GetStaticBox(), min=2, max=50, initial=16)
        grid.Add(self.endpoint_max_hops, 0)
        criteria.Add(grid, 0, wx.EXPAND | wx.ALL, 7)
        root.Add(criteria, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        preview_box = wx.StaticBoxSizer(wx.StaticBox(panel, label="Resolved endpoints"), wx.VERTICAL)
        self.endpoint_preview = wx.ListCtrl(preview_box.GetStaticBox(), style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for index, (label, width) in enumerate((
            ("Matched Label", 200), ("Endpoint", 105), ("Role", 90),
            ("Value", 145), ("Pin Function", 125), ("Terminal Net", 180),
            ("Components In Between", 190), ("Ordered Trace", 380), ("Hops", 55),
        )):
            self.endpoint_preview.InsertColumn(index, label, width=width)
        self.endpoint_preview.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.OnEndpointTraceRowActivated)
        preview_box.Add(self.endpoint_preview, 1, wx.EXPAND | wx.ALL, 3)
        self.endpoint_summary = wx.StaticText(
            preview_box.GetStaticBox(),
            label="Enter label and endpoint patterns, then preview the resolved pin map.",
        )
        preview_box.Add(self.endpoint_summary, 0, wx.EXPAND | wx.ALL, 5)
        root.Add(preview_box, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        actions = wx.BoxSizer(wx.HORIZONTAL)
        preview = wx.Button(panel, label="Preview Endpoint Map")
        preview.Bind(wx.EVT_BUTTON, self.OnEndpointTracePreview)
        actions.Add(preview, 0, wx.RIGHT, 6)
        export_csv = wx.Button(panel, label="Export CSV...")
        export_csv.Bind(wx.EVT_BUTTON, lambda event: self.OnEndpointTraceExport("csv"))
        actions.Add(export_csv, 0, wx.RIGHT, 6)
        export_md = wx.Button(panel, label="Export Markdown...")
        export_md.Bind(wx.EVT_BUTTON, lambda event: self.OnEndpointTraceExport("md"))
        actions.Add(export_md, 0)
        root.Add(actions, 0, wx.ALL, 10)

        panel.SetSizer(root)
        return panel

    def _create_controller_map_tab(self):
        """Create the safeguarded controller-to-connector mapping workspace."""
        panel = wx.Panel(self.notebook)
        root = wx.BoxSizer(wx.VERTICAL)
        root.Add(
            wx.StaticText(
                panel,
                label="Map selected controller/IC pins to connector pins across exact, reviewable "
                      "component pin pairs. Source and connector describe report scope, not signal direction.",
            ),
            0,
            wx.EXPAND | wx.ALL,
            8,
        )

        scope = wx.StaticBoxSizer(wx.StaticBox(panel, label="Endpoint scope and limits"), wx.VERTICAL)
        scope_grid = wx.FlexGridSizer(2, 6, 6, 8)
        scope_grid.AddGrowableCol(1)
        scope_grid.AddGrowableCol(3)
        scope_grid.Add(wx.StaticText(scope.GetStaticBox(), label="Controller / source refs"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.map_source_refs = wx.TextCtrl(scope.GetStaticBox(), value="U*")
        self.map_source_refs.SetToolTip("Comma-separated exact references or wildcards, for example U1,U3 or U*.")
        scope_grid.Add(self.map_source_refs, 1, wx.EXPAND)
        scope_grid.Add(wx.StaticText(scope.GetStaticBox(), label="Connector refs"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.map_connector_refs = wx.TextCtrl(scope.GetStaticBox(), value="J*")
        self.map_connector_refs.SetToolTip("Comma-separated exact references or wildcards.")
        scope_grid.Add(self.map_connector_refs, 1, wx.EXPAND)
        use_selection = wx.Button(scope.GetStaticBox(), label="Use PCB Selection")
        use_selection.Bind(wx.EVT_BUTTON, self.OnControllerMapUseSelection)
        scope_grid.Add(use_selection, 0)
        scope_grid.AddSpacer(1)
        scope_grid.Add(wx.StaticText(scope.GetStaticBox(), label="Maximum component hops"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.map_max_hops = wx.SpinCtrl(scope.GetStaticBox(), min=1, max=50, initial=12)
        scope_grid.Add(self.map_max_hops, 0)
        scope_grid.Add(wx.StaticText(scope.GetStaticBox(), label="Maximum routes"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.map_max_paths = wx.SpinCtrl(scope.GetStaticBox(), min=1, max=50000, initial=2000)
        scope_grid.Add(self.map_max_paths, 0)
        self.map_include_ambiguous = wx.CheckBox(scope.GetStaticBox(), label="Show ambiguous routes")
        self.map_include_ambiguous.SetValue(True)
        scope_grid.Add(self.map_include_ambiguous, 0, wx.ALIGN_CENTER_VERTICAL)
        scope_grid.AddSpacer(1)
        scope.Add(scope_grid, 0, wx.EXPAND | wx.ALL, 6)
        root.Add(scope, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        rules_box = wx.StaticBoxSizer(wx.StaticBox(panel, label="Approved pin-pair crossings"), wx.HORIZONTAL)
        passive_column = wx.BoxSizer(wx.VERTICAL)
        passive_column.Add(wx.StaticText(rules_box.GetStaticBox(), label="Fixed/passive rules"), 0, wx.BOTTOM, 3)
        self.map_passive_rules = wx.TextCtrl(
            rules_box.GetStaticBox(),
            value=DEFAULT_PASSIVE_RULE_TEXT.rstrip(),
            size=(-1, 92),
            style=wx.TE_MULTILINE,
        )
        self.map_passive_rules.SetToolTip(
            "Format: reference wildcard | entry-exit pin pair | passive | note. "
            "Capacitors are excluded because they are normally shunts."
        )
        passive_column.Add(self.map_passive_rules, 1, wx.EXPAND)
        rules_box.Add(passive_column, 1, wx.EXPAND | wx.ALL, 6)

        active_column = wx.BoxSizer(wx.VERTICAL)
        active_header = wx.BoxSizer(wx.HORIZONTAL)
        active_header.Add(wx.StaticText(rules_box.GetStaticBox(), label="Conditional active-device rules"), 0, wx.ALIGN_CENTER_VERTICAL)
        active_header.AddStretchSpacer()
        self.map_include_active = wx.CheckBox(rules_box.GetStaticBox(), label="Enable conditional active paths")
        self.map_include_active.SetToolTip(
            "Required for MOSFET, BJT, jumper-state, and IC crossings. "
            "Results remain conditional because device state is not inferred."
        )
        active_header.Add(self.map_include_active, 0)
        active_column.Add(active_header, 0, wx.EXPAND | wx.BOTTOM, 3)
        self.map_active_rules = wx.TextCtrl(
            rules_box.GetStaticBox(),
            value=ACTIVE_RULE_EXAMPLES.rstrip(),
            size=(-1, 92),
            style=wx.TE_MULTILINE,
        )
        self.map_active_rules.SetToolTip(
            "Edit these examples to exact references and actual pin numbers/functions. "
            "A reference match alone never permits an all-pin crossing."
        )
        active_column.Add(self.map_active_rules, 1, wx.EXPAND)
        rules_box.Add(active_column, 1, wx.EXPAND | wx.ALL, 6)
        root.Add(rules_box, 0, wx.EXPAND | wx.ALL, 8)

        preview_box = wx.StaticBoxSizer(wx.StaticBox(panel, label="Auditable route preview"), wx.VERTICAL)
        self.controller_map_preview = wx.ListCtrl(preview_box.GetStaticBox(), style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for index, (label, width) in enumerate((
            ("Controller", 90), ("Pin", 60), ("Function", 105), ("Source Net", 150),
            ("Connector", 90), ("Pin", 60), ("Connector Net", 150),
            ("Inline Components", 150), ("Pin Transitions", 220),
            ("Status", 85), ("Confidence", 85), ("Ordered Path", 420),
        )):
            self.controller_map_preview.InsertColumn(index, label, width=width)
        self.controller_map_preview.Bind(
            wx.EVT_LIST_ITEM_ACTIVATED, self.OnControllerMapRowActivated
        )
        preview_box.Add(self.controller_map_preview, 1, wx.EXPAND | wx.ALL, 3)
        self.controller_map_summary = wx.StaticText(
            preview_box.GetStaticBox(),
            label="Preview is read-only. No PCB objects are created or modified.",
        )
        preview_box.Add(self.controller_map_summary, 0, wx.EXPAND | wx.ALL, 5)
        root.Add(preview_box, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        actions = wx.BoxSizer(wx.HORIZONTAL)
        preview = wx.Button(panel, label="Preview Controller Map")
        preview.Bind(wx.EVT_BUTTON, self.OnControllerMapPreview)
        actions.Add(preview, 0, wx.RIGHT, 6)
        export_csv = wx.Button(panel, label="Export CSV...")
        export_csv.Bind(wx.EVT_BUTTON, lambda event: self.OnControllerMapExport("csv"))
        actions.Add(export_csv, 0, wx.RIGHT, 6)
        export_md = wx.Button(panel, label="Export Markdown...")
        export_md.Bind(wx.EVT_BUTTON, lambda event: self.OnControllerMapExport("md"))
        actions.Add(export_md, 0)
        root.Add(actions, 0, wx.ALL, 10)

        panel.SetSizer(root)
        return panel

    def _create_signal_flow_tab(self):
        """Create the Signal Flow tab."""
        panel = wx.Panel(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)
        
        # Source/Destination selection
        sel_sizer = wx.FlexGridSizer(2, 4, 5, 10)
        sel_sizer.AddGrowableCol(1)
        sel_sizer.AddGrowableCol(3)
        
        sel_sizer.Add(wx.StaticText(panel, label="Source:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.source_pattern = wx.TextCtrl(panel, value="J*")
        self.source_pattern.SetToolTip("Source components (wildcards: * ?)")
        sel_sizer.Add(self.source_pattern, 1, wx.EXPAND)
        
        sel_sizer.Add(wx.StaticText(panel, label="Destination:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.dest_pattern = wx.TextCtrl(panel, value="U*")
        self.dest_pattern.SetToolTip("Destination components (wildcards: * ?)")
        sel_sizer.Add(self.dest_pattern, 1, wx.EXPAND)
        
        sizer.Add(sel_sizer, 0, wx.EXPAND | wx.ALL, 10)
        
        # Options
        opt_sizer = wx.BoxSizer(wx.HORIZONTAL)
        
        self.sf_include_intermediates = wx.CheckBox(panel, label="Include Intermediates")
        opt_sizer.Add(self.sf_include_intermediates, 0, wx.ALL, 5)
        
        self.sf_include_power = wx.CheckBox(panel, label="Include Power Nets")
        opt_sizer.Add(self.sf_include_power, 0, wx.ALL, 5)

        self.sf_consolidate = wx.CheckBox(panel, label="Consolidate repeated routes")
        self.sf_consolidate.SetValue(True)
        self.sf_consolidate.SetToolTip("Group many pad-to-pad rows into one source/net/destination route with pin lists.")
        opt_sizer.Add(self.sf_consolidate, 0, wx.ALL, 5)
        
        sizer.Add(opt_sizer, 0, wx.EXPAND | wx.ALL, 5)
        
        # Preview area
        preview_sizer = wx.StaticBoxSizer(wx.StaticBox(panel, label="Preview"), wx.VERTICAL)
        self.sf_preview = wx.ListCtrl(preview_sizer.GetStaticBox(), style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for index, (label, width) in enumerate((
            ("From", 120), ("Pins", 100), ("Net", 190), ("Class", 85),
            ("Protocol", 80), ("Via", 180), ("To", 120), ("Pins", 100),
            ("Path", 240), ("Links", 65),
        )):
            self.sf_preview.InsertColumn(index, label, width=width)
        self.sf_preview.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.OnSignalFlowRowActivated)
        preview_sizer.Add(self.sf_preview, 1, wx.EXPAND | wx.ALL, 2)
        self.sf_summary = wx.StaticText(preview_sizer.GetStaticBox(), label="Preview a route to see explicit source, intermediate, and destination context.")
        preview_sizer.Add(self.sf_summary, 0, wx.EXPAND | wx.ALL, 4)
        sizer.Add(preview_sizer, 1, wx.EXPAND | wx.ALL, 5)
        
        # Buttons
        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
        
        preview_btn = wx.Button(panel, label="Preview")
        preview_btn.Bind(wx.EVT_BUTTON, self.OnSignalFlowPreview)
        btn_sizer.Add(preview_btn, 0, wx.ALL, 5)
        
        export_csv_btn = wx.Button(panel, label="Export CSV")
        export_csv_btn.Bind(wx.EVT_BUTTON, lambda e: self.OnSignalFlowExport('csv'))
        btn_sizer.Add(export_csv_btn, 0, wx.ALL, 5)
        
        export_md_btn = wx.Button(panel, label="Export Markdown")
        export_md_btn.Bind(wx.EVT_BUTTON, lambda e: self.OnSignalFlowExport('md'))
        btn_sizer.Add(export_md_btn, 0, wx.ALL, 5)
        
        export_svg_btn = wx.Button(panel, label="Export SVG Diagram")
        export_svg_btn.Bind(wx.EVT_BUTTON, lambda e: self.OnSignalFlowExport('svg'))
        btn_sizer.Add(export_svg_btn, 0, wx.ALL, 5)
        
        sizer.Add(btn_sizer, 0, wx.ALIGN_CENTER | wx.ALL, 5)
        
        panel.SetSizer(sizer)
        return panel

    def _create_ic_chart_tab(self):
        """Create the IC Signal Chart tab."""
        panel = wx.Panel(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)
        
        # IC selection
        sel_sizer = wx.BoxSizer(wx.HORIZONTAL)
        sel_sizer.Add(wx.StaticText(panel, label="Select IC:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 5)
        
        self.ic_combo = ReadableComboBox(panel, choices=self.all_ics, style=wx.CB_DROPDOWN)
        if self.all_ics:
            self.ic_combo.SetValue(self.all_ics[0])
        sel_sizer.Add(self.ic_combo, 1, wx.ALL, 5)
        
        self.ic_include_power = wx.CheckBox(panel, label="Include Power Nets")
        sel_sizer.Add(self.ic_include_power, 0, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 5)
        
        sizer.Add(sel_sizer, 0, wx.EXPAND | wx.ALL, 5)
        
        # Table and visual chart are generated from the same rows.
        preview_sizer = wx.StaticBoxSizer(wx.StaticBox(panel, label="IC Pin Connections and Flow Chart"), wx.VERTICAL)
        ic_content = wx.BoxSizer(wx.HORIZONTAL)
        self.ic_preview = wx.ListCtrl(preview_sizer.GetStaticBox(), style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for index, (label, width) in enumerate((
            ("IC Pin", 80), ("Net", 180), ("Class", 80), ("Protocol", 75),
            ("Destination", 110), ("Dest Pin", 80), ("Destination Value", 160),
        )):
            self.ic_preview.InsertColumn(index, label, width=width)
        self.ic_preview.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.OnICChartRowActivated)
        ic_content.Add(self.ic_preview, 1, wx.EXPAND | wx.ALL, 2)
        self.ic_visual_preview = NativeSvgPreview(preview_sizer.GetStaticBox())
        ic_content.Add(self.ic_visual_preview, 1, wx.EXPAND | wx.ALL, 2)
        preview_sizer.Add(ic_content, 1, wx.EXPAND)
        self.ic_summary = wx.StaticText(preview_sizer.GetStaticBox(), label="Preview an IC to generate both the table and visual flow chart.")
        preview_sizer.Add(self.ic_summary, 0, wx.EXPAND | wx.ALL, 4)
        sizer.Add(preview_sizer, 1, wx.EXPAND | wx.ALL, 5)
        
        # Buttons
        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
        
        preview_btn = wx.Button(panel, label="Preview")
        preview_btn.Bind(wx.EVT_BUTTON, self.OnICChartPreview)
        btn_sizer.Add(preview_btn, 0, wx.ALL, 5)
        
        export_csv_btn = wx.Button(panel, label="Export CSV")
        export_csv_btn.Bind(wx.EVT_BUTTON, lambda e: self.OnICChartExport('csv'))
        btn_sizer.Add(export_csv_btn, 0, wx.ALL, 5)
        
        export_md_btn = wx.Button(panel, label="Export Markdown")
        export_md_btn.Bind(wx.EVT_BUTTON, lambda e: self.OnICChartExport('md'))
        btn_sizer.Add(export_md_btn, 0, wx.ALL, 5)
        
        export_svg_btn = wx.Button(panel, label="Export SVG Chart")
        export_svg_btn.Bind(wx.EVT_BUTTON, lambda e: self.OnICChartExport('svg'))
        btn_sizer.Add(export_svg_btn, 0, wx.ALL, 5)
        
        sizer.Add(btn_sizer, 0, wx.ALIGN_CENTER | wx.ALL, 5)
        
        panel.SetSizer(sizer)
        return panel

    def _create_diagram_tab(self):
        """Create an embedded visual block-diagram workspace."""
        panel = wx.Panel(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        controls = wx.StaticBoxSizer(wx.StaticBox(panel, label="Diagram scope"), wx.VERTICAL)
        scope_row = wx.BoxSizer(wx.HORIZONTAL)
        scope_row.Add(wx.StaticText(controls.GetStaticBox(), label="Components"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.diagram_refs = wx.TextCtrl(controls.GetStaticBox(), value="J*,U*")
        self.diagram_refs.SetToolTip("Comma-separated references or wildcards. Leave blank to use the extraction preview.")
        scope_row.Add(self.diagram_refs, 1, wx.RIGHT, 12)
        self.diagram_mode = wx.RadioBox(
            controls.GetStaticBox(),
            label="Diagram type",
            choices=("System map", "Signal flow", "Power flow", "Pin-to-pin interfaces"),
            majorDimension=2,
            style=wx.RA_SPECIFY_COLS,
        )
        scope_row.Add(self.diagram_mode, 0)
        controls.Add(scope_row, 0, wx.EXPAND | wx.ALL, 6)

        interface_row = wx.BoxSizer(wx.HORIZONTAL)
        interface_row.Add(wx.StaticText(controls.GetStaticBox(), label="Center IC"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.diagram_center = wx.ComboBox(controls.GetStaticBox(), choices=self.all_ics)
        self.diagram_center.SetHint("Reference, e.g. U1")
        interface_row.Add(self.diagram_center, 0, wx.RIGHT, 16)
        interface_row.Add(wx.StaticText(controls.GetStaticBox(), label="Protocol labels"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.diagram_protocols = wx.TextCtrl(controls.GetStaticBox(), style=wx.TE_MULTILINE, size=(-1, 48))
        self.diagram_protocols.SetHint("Optional: CAN*=CAN, GPIO*=GPIO; one pattern=label per line")
        interface_row.Add(self.diagram_protocols, 1, wx.EXPAND)
        controls.Add(interface_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        action_row = wx.BoxSizer(wx.HORIZONTAL)
        refresh = wx.Button(controls.GetStaticBox(), label="Refresh Visual Preview")
        refresh.Bind(wx.EVT_BUTTON, self.OnDiagramPreview)
        action_row.Add(refresh, 0, wx.RIGHT, 6)
        use_extract = wx.Button(controls.GetStaticBox(), label="Use Extraction Preview")
        use_extract.Bind(wx.EVT_BUTTON, self.OnUseExtractionForDiagram)
        action_row.Add(use_extract, 0, wx.RIGHT, 6)
        self.export_diagram_btn = wx.Button(controls.GetStaticBox(), label="Export This SVG...")
        self.export_diagram_btn.Enable(False)
        self.export_diagram_btn.Bind(wx.EVT_BUTTON, self.OnExportDiagramPreview)
        action_row.Add(self.export_diagram_btn, 0, wx.RIGHT, 6)
        self.export_interface_btn = wx.Button(controls.GetStaticBox(), label="Export Interactive HTML...")
        self.export_interface_btn.Enable(False)
        self.export_interface_btn.Bind(wx.EVT_BUTTON, self.OnExportInterfaceDiagram)
        action_row.Add(self.export_interface_btn, 0)
        controls.Add(action_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        sizer.Add(controls, 0, wx.EXPAND | wx.ALL, 8)

        preview_box = wx.StaticBoxSizer(wx.StaticBox(panel, label="Visual preview"), wx.VERTICAL)
        self.diagram_preview = NativeSvgPreview(preview_box.GetStaticBox(), self._diagram_net_selected)
        preview_box.Add(self.diagram_preview, 1, wx.EXPAND | wx.ALL, 4)
        self.diagram_summary = wx.StaticText(preview_box.GetStaticBox(), label="Choose components and refresh the preview. No PCB objects are changed.")
        preview_box.Add(self.diagram_summary, 0, wx.EXPAND | wx.ALL, 5)
        sizer.Add(preview_box, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.diagram_refs.Bind(wx.EVT_TEXT, self._invalidate_diagram)
        self.diagram_center.Bind(wx.EVT_TEXT, self._invalidate_diagram)
        self.diagram_protocols.Bind(wx.EVT_TEXT, self._invalidate_diagram)
        self.diagram_mode.Bind(wx.EVT_RADIOBOX, self._invalidate_diagram)
        self.diagram_center.Enable(False)
        self.diagram_protocols.Enable(False)

        panel.SetSizer(sizer)
        return panel

    def _create_power_tree_tab(self):
        """Create shared net rules and automatic power-tree workspace."""
        panel = wx.Panel(self.notebook)
        root = wx.BoxSizer(wx.VERTICAL)

        rules = wx.StaticBoxSizer(wx.StaticBox(panel, label="Shared Net Classification Rules"), wx.VERTICAL)
        grid = wx.FlexGridSizer(4, 2, 5, 8)
        grid.AddGrowableCol(1)
        rule_rows = (
            ("Power patterns", "power_patterns_ctrl", self.extractor.power_net_patterns),
            ("Supply patterns", "supply_patterns_ctrl", self.extractor.supply_net_patterns),
            ("Ground patterns", "ground_patterns_ctrl", self.extractor.ground_net_patterns),
            ("Force-signal patterns", "signal_patterns_ctrl", self.extractor.signal_net_patterns),
        )
        for label, attribute, values in rule_rows:
            grid.Add(wx.StaticText(rules.GetStaticBox(), label=label), 0, wx.ALIGN_CENTER_VERTICAL)
            control = wx.TextCtrl(rules.GetStaticBox(), value=", ".join(values))
            control.SetToolTip("Comma, semicolon, or newline-separated wildcards. * and ? are supported.")
            setattr(self, attribute, control)
            grid.Add(control, 1, wx.EXPAND)
        rules.Add(grid, 0, wx.EXPAND | wx.ALL, 6)
        rule_actions = wx.BoxSizer(wx.HORIZONTAL)
        apply_rules = wx.Button(rules.GetStaticBox(), label="Apply Rules")
        apply_rules.Bind(wx.EVT_BUTTON, self.OnApplyNetRules)
        rule_actions.Add(apply_rules, 0, wx.RIGHT, 6)
        build_tree = wx.Button(rules.GetStaticBox(), label="Build Power Tree")
        build_tree.Bind(wx.EVT_BUTTON, self.OnBuildPowerTree)
        rule_actions.Add(build_tree, 0, wx.RIGHT, 6)
        self.export_power_tree_svg = wx.Button(rules.GetStaticBox(), label="Export Tree SVG...")
        self.export_power_tree_svg.Enable(False)
        self.export_power_tree_svg.Bind(wx.EVT_BUTTON, self.OnExportPowerTreeSvg)
        rule_actions.Add(self.export_power_tree_svg, 0, wx.RIGHT, 6)
        self.export_power_tree_csv = wx.Button(rules.GetStaticBox(), label="Export Tree CSV...")
        self.export_power_tree_csv.Enable(False)
        self.export_power_tree_csv.Bind(wx.EVT_BUTTON, self.OnExportPowerTreeCsv)
        rule_actions.Add(self.export_power_tree_csv, 0)
        rules.Add(rule_actions, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        root.Add(rules, 0, wx.EXPAND | wx.ALL, 8)

        splitter = wx.SplitterWindow(panel, style=wx.SP_LIVE_UPDATE)
        left = wx.Panel(splitter)
        right = wx.Panel(splitter)
        left_sizer = wx.BoxSizer(wx.VERTICAL)
        result_tabs = wx.Notebook(left)
        self.power_net_list = wx.ListCtrl(result_tabs, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for index, (label, width) in enumerate((("Net", 190), ("Class", 85), ("Pads", 65), ("Voltage", 80))):
            self.power_net_list.InsertColumn(index, label, width=width)
        self.power_net_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.OnPowerNetRowActivated)
        result_tabs.AddPage(self.power_net_list, "Classified Nets")
        self.power_edge_list = wx.ListCtrl(result_tabs, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for index, (label, width) in enumerate((("From Rail", 150), ("Via", 80), ("Function", 105), ("To Rail", 150), ("Confidence", 105))):
            self.power_edge_list.InsertColumn(index, label, width=width)
        result_tabs.AddPage(self.power_edge_list, "Power Paths")
        self.power_issue_list = wx.ListCtrl(result_tabs, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for index, (label, width) in enumerate((("Severity", 75), ("Check", 150), ("Item", 90), ("Detail", 360))):
            self.power_issue_list.InsertColumn(index, label, width=width)
        result_tabs.AddPage(self.power_issue_list, "Checks")
        left_sizer.Add(result_tabs, 1, wx.EXPAND)
        left.SetSizer(left_sizer)

        right_sizer = wx.BoxSizer(wx.VERTICAL)
        self.power_tree_preview = NativeSvgPreview(right, self._diagram_net_selected)
        right_sizer.Add(self.power_tree_preview, 1, wx.EXPAND)
        self.power_tree_summary = wx.StaticText(right, label="Apply classification rules, then build the inferred rail topology.")
        right_sizer.Add(self.power_tree_summary, 0, wx.EXPAND | wx.ALL, 5)
        right.SetSizer(right_sizer)
        splitter.SplitVertically(left, right, 545)
        splitter.SetMinimumPaneSize(280)
        root.Add(splitter, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        panel.SetSizer(root)
        self._populate_net_classification_table()
        return panel

    # ==================== Event Handlers ====================
    
    def OnClose(self, event):
        if self._pin_review:
            self._pin_review.stop()
        if self.auto_refresh_timer.IsRunning():
            self.auto_refresh_timer.Stop()
        self.Destroy()

    def OnHelp(self, event):
        open_help(self, "help.html")

    def _find_net_code(self, net_name):
        if not net_name:
            return None
        try:
            net_info = self.board.FindNet(net_name)
            if net_info is not None:
                if hasattr(net_info, "GetNetCode"):
                    return int(net_info.GetNetCode())
                if isinstance(net_info, int):
                    return net_info
        except Exception:
            pass
        for footprint in self.board.GetFootprints():
            for pad in footprint.Pads():
                try:
                    net = pad.GetNet()
                    if net and str(net.GetNetname()) == net_name:
                        if hasattr(pad, "GetNetCode"):
                            return int(pad.GetNetCode())
                        return int(net.GetNetCode())
                except Exception:
                    continue
        for item in getattr(self.board, "GetTracks", lambda: [])():
            try:
                if str(item.GetNetname()) == net_name:
                    return int(item.GetNetCode())
            except Exception:
                continue
        return None

    def _highlight_net(self, net_name):
        if getattr(pcbnew, "_wayricad_ipc", False):
            from wayricad_runtime.analysis_selection import select_origin
            from wayricad_runtime.context import redact_error
            try:
                count = select_origin(self.board.GetFileName(), net=net_name, launch_context=self._origin_context)
            except Exception as exc:
                self.status_text.SetLabel("Cannot highlight this net: " + redact_error(exc))
                return False
            self.net_action_combo.SetValue(net_name)
            self.status_text.SetLabel(f"Highlighted {count} items on {net_name} in PCB Editor.")
            return True
        code = self._find_net_code(net_name)
        if code is None:
            self.status_text.SetLabel(f"Net not found on the PCB: {net_name}")
            return False
        highlighted = False
        for method_name in ("SetHighLightNet", "SetHighlightNet", "HighlightNet"):
            method = getattr(self.board, method_name, None)
            if not callable(method):
                continue
            try:
                method(code)
                highlighted = True
                break
            except Exception:
                continue
        pcbnew.Refresh()
        if highlighted:
            self.net_action_combo.SetValue(net_name)
            self.status_text.SetLabel(f"Highlighted {net_name} (net code {code}) in PCB Editor.")
            return True
        self.status_text.SetLabel(f"KiCad did not expose a compatible net highlight method for {net_name}.")
        return False

    def _select_net_copper(self, net_name):
        code = self._find_net_code(net_name)
        if code is None:
            self.status_text.SetLabel(f"Net not found on the PCB: {net_name}")
            return 0
        selected = 0
        collections = [list(getattr(self.board, "GetTracks", lambda: [])())]
        try:
            collections.append(list(self.board.Zones()))
        except Exception:
            try:
                collections.append(list(self.board.GetZones()))
            except Exception:
                pass
        for collection in collections:
            for item in collection:
                try:
                    if hasattr(item, "ClearSelected"):
                        item.ClearSelected()
                    if int(item.GetNetCode()) == code and hasattr(item, "SetSelected"):
                        item.SetSelected()
                        selected += 1
                except Exception:
                    continue
        pcbnew.Refresh()
        self.net_action_combo.SetValue(net_name)
        self.status_text.SetLabel(f"Selected {selected} routed copper items on {net_name}.")
        return selected

    def OnHighlightChosenNet(self, event):
        net_name = self.net_action_combo.GetValue().strip()
        if net_name:
            self._highlight_net(net_name)

    def OnSelectChosenNet(self, event):
        net_name = self.net_action_combo.GetValue().strip()
        if net_name:
            self._select_net_copper(net_name)

    def OnClearNetHighlight(self, event):
        cleared = False
        for method_name in ("SetHighLightNet", "SetHighlightNet"):
            method = getattr(self.board, method_name, None)
            if callable(method):
                try:
                    method(-1)
                    cleared = True
                    break
                except Exception:
                    continue
        pcbnew.Refresh()
        self.status_text.SetLabel("Cleared PCB net highlight." if cleared else "No compatible highlight-clear method was available.")

    def OnApplyNetRules(self, event):
        self.extractor.configure_net_patterns(
            power_net_patterns=DataExtractor.parse_pattern_text(self.power_patterns_ctrl.GetValue()),
            signal_net_patterns=DataExtractor.parse_pattern_text(self.signal_patterns_ctrl.GetValue()),
            ground_net_patterns=DataExtractor.parse_pattern_text(self.ground_patterns_ctrl.GetValue()),
            supply_net_patterns=DataExtractor.parse_pattern_text(self.supply_patterns_ctrl.GetValue()),
        )
        self._populate_net_classification_table()
        self.power_tree_result = {"nodes": [], "edges": [], "issues": [], "roots": []}
        self.current_power_tree_svg = ""
        self.export_power_tree_svg.Enable(False)
        self.export_power_tree_csv.Enable(False)
        self.status_text.SetLabel("Applied shared net rules to extraction, signal flow, IC charts, diagrams, and power-tree analysis.")

    def _populate_net_classification_table(self):
        if not hasattr(self, "power_net_list"):
            return
        self.power_net_list.DeleteAllItems()
        pad_map = self.extractor.get_net_to_pads_map()
        for net_name in sorted(self.extractor.all_nets, key=DataExtractor.natural_sort_key):
            net_type = self.extractor.classify_net(net_name)
            voltage = PowerTreeAnalyzer.parse_voltage(net_name)
            index = self.power_net_list.InsertItem(self.power_net_list.GetItemCount(), str(net_name))
            self.power_net_list.SetItem(index, 1, net_type)
            self.power_net_list.SetItem(index, 2, str(len(pad_map.get(net_name, []))))
            self.power_net_list.SetItem(index, 3, f"{voltage:g} V" if voltage is not None else "")
            colors = {"ground": "#d9e1e8", "supply": "#ffe0a6", "power": "#ffd0c7", "signal": "#ffffff"}
            self.power_net_list.SetItemBackgroundColour(index, colors.get(net_type, "#ffffff"))
            self.power_net_list.SetItemTextColour(index, "#202124")

    def OnPowerNetRowActivated(self, event):
        net_name = self.power_net_list.GetItemText(event.GetIndex())
        self.net_action_combo.SetValue(net_name)
        self._highlight_net(net_name)

    def OnBuildPowerTree(self, event):
        self.OnApplyNetRules(event)
        self.power_tree_result = PowerTreeAnalyzer(self.extractor).analyze()
        self.current_power_tree_svg = generate_power_tree_svg(self.power_tree_result)
        self.power_edge_list.DeleteAllItems()
        for edge in self.power_tree_result["edges"]:
            index = self.power_edge_list.InsertItem(self.power_edge_list.GetItemCount(), str(edge["Source Net"]))
            for column, key in enumerate(("Component", "Function", "Destination Net", "Confidence"), 1):
                self.power_edge_list.SetItem(index, column, str(edge.get(key, "")))
        self.power_issue_list.DeleteAllItems()
        severity_colors = {"Error": "#ffc7c7", "Warning": "#ffe4b5", "Info": "#d9ecf5"}
        for issue in self.power_tree_result["issues"]:
            index = self.power_issue_list.InsertItem(self.power_issue_list.GetItemCount(), str(issue["Severity"]))
            for column, key in enumerate(("Category", "Item", "Detail"), 1):
                self.power_issue_list.SetItem(index, column, str(issue.get(key, "")))
            self.power_issue_list.SetItemBackgroundColour(index, severity_colors.get(issue["Severity"], "#ffffff"))
            self.power_issue_list.SetItemTextColour(index, "#202124")
        self.power_tree_preview.SetSVG(self.current_power_tree_svg)
        self.export_power_tree_svg.Enable(True)
        self.export_power_tree_csv.Enable(True)
        self.power_tree_summary.SetLabel(
            f"{len(self.power_tree_result['nodes'])} rails | {len(self.power_tree_result['edges'])} conversion/filter paths | "
            f"{len(self.power_tree_result['issues'])} findings | roots: {', '.join(self.power_tree_result['roots']) or 'none'}"
        )
        self.status_text.SetLabel("Built the inferred PCB power tree and completed topology checks.")

    @staticmethod
    def _svg_html(svg):
        return (
            "<!doctype html><meta charset='utf-8'><style>"
            "html,body{margin:0;background:#15191d;height:100%;overflow:auto}"
            "svg{display:block;min-width:900px;width:100%;height:auto;margin:0 auto}"
            "</style>" + svg
        )

    @staticmethod
    def _interactive_svg_html(svg):
        """Wrap an SVG in a picture-like pan/zoom viewport."""
        return """<!doctype html><meta charset="utf-8"><style>
html,body{margin:0;width:100%;height:100%;overflow:hidden;background:#15191d;color:#eef2f6;font:13px Segoe UI,sans-serif}
#toolbar{position:fixed;z-index:5;right:12px;top:10px;display:flex;gap:4px;padding:5px;background:#202630;border:1px solid #657080;border-radius:5px;box-shadow:0 2px 8px #0008}
#toolbar button{width:38px;height:30px;border:1px solid #6f7b89;background:#303844;color:#fff;border-radius:3px;font-size:15px;cursor:pointer}
#toolbar button.fit{width:48px;font-size:12px}#toolbar button:hover{background:#435064}
#stage{position:absolute;inset:0;overflow:auto;cursor:grab;user-select:none;padding:8px;box-sizing:border-box}
#stage.dragging{cursor:grabbing}#host{transform-origin:0 0;width:max-content;height:max-content}svg{display:block;max-width:none;height:auto}
</style><div id="toolbar"><button title="Zoom out" onclick="zoomBy(0.8)">-</button><button title="Zoom in" onclick="zoomBy(1.25)">+</button><button class="fit" title="Fit diagram" onclick="fitView()">Fit</button><button class="fit" title="Actual size" onclick="setScale(1)">100%</button></div><div id="stage"><div id="host">""" + svg + """</div></div><script>
const stage=document.getElementById('stage'),host=document.getElementById('host'),svg=host.querySelector('svg');
const vb=(svg.getAttribute('viewBox')||'0 0 1200 800').split(/\\s+/).map(Number);const baseW=vb[2],baseH=vb[3];let scale=1,drag=false,lastX=0,lastY=0;
function setScale(next,cx=stage.clientWidth/2,cy=stage.clientHeight/2){next=Math.max(.15,Math.min(6,next));const wx=(stage.scrollLeft+cx)/scale,wy=(stage.scrollTop+cy)/scale;scale=next;svg.style.width=(baseW*scale)+'px';svg.style.height=(baseH*scale)+'px';stage.scrollLeft=wx*scale-cx;stage.scrollTop=wy*scale-cy}
function zoomBy(f){setScale(scale*f)}function fitView(){setScale(Math.min((stage.clientWidth-24)/baseW,(stage.clientHeight-24)/baseH,1),0,0);stage.scrollLeft=0;stage.scrollTop=0}
stage.addEventListener('wheel',e=>{e.preventDefault();const r=stage.getBoundingClientRect();setScale(scale*(e.deltaY<0?1.12:.89),e.clientX-r.left,e.clientY-r.top)},{passive:false});
stage.addEventListener('mousedown',e=>{if(e.target.closest('.net-row'))return;drag=true;lastX=e.clientX;lastY=e.clientY;stage.classList.add('dragging')});
window.addEventListener('mousemove',e=>{if(!drag)return;stage.scrollLeft-=e.clientX-lastX;stage.scrollTop-=e.clientY-lastY;lastX=e.clientX;lastY=e.clientY});
window.addEventListener('mouseup',()=>{drag=false;stage.classList.remove('dragging')});
stage.addEventListener('dblclick',e=>{if(!e.target.closest('.net-row'))fitView()});
document.querySelectorAll('.net-row').forEach(row=>row.addEventListener('click',()=>{const net=row.dataset.net;if(net)location.href='wayricad://net/'+encodeURIComponent(net)}));
setTimeout(fitView,50);
</script>"""

    def OnDiagramNavigation(self, event):
        url = event.GetURL()
        prefix = "wayricad://net/"
        if not url.startswith(prefix):
            return
        event.Veto()
        net_name = unquote(url[len(prefix):]).strip("/")
        if net_name:
            self.net_action_combo.SetValue(net_name)
            self._highlight_net(net_name)

    def OnExportPowerTreeSvg(self, event):
        if self.current_power_tree_svg:
            self._save_file(self.current_power_tree_svg, "SVG", "wayricad_power_tree.svg")

    def OnExportPowerTreeCsv(self, event):
        if not self.power_tree_result.get("nodes"):
            return
        rows = []
        for edge in self.power_tree_result["edges"]:
            rows.append({"Record Type": "Power Path", **edge})
        for issue in self.power_tree_result["issues"]:
            rows.append({"Record Type": "Issue", **issue})
        headers = []
        for row in rows:
            for key in row:
                if key not in headers:
                    headers.append(key)
        stream = StringIO()
        writer = csv.DictWriter(stream, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)
        self._save_file(stream.getvalue(), "CSV", "wayricad_power_tree.csv")

    def OnAutoRefreshToggle(self, event):
        """Toggle auto-refresh timer on/off."""
        if self.auto_refresh_cb.IsChecked():
            # Start timer - check every 500ms
            self.auto_refresh_timer.Start(500)
            self.auto_status.SetLabel("(Active)")
            self.status_text.SetLabel("Auto-refresh enabled. Click components on PCB to add them.")
        else:
            self.auto_refresh_timer.Stop()
            self.auto_status.SetLabel("")
            self.status_text.SetLabel("Auto-refresh disabled.")

    def OnAutoRefreshTimer(self, event):
        """Timer callback - check for newly selected components."""
        try:
            # Get currently selected footprints from PCB
            currently_selected = {fp.GetReference(): fp for fp in selected_footprints(self.board)}
            
            # Find new selections (not already in our list)
            existing_refs = {fp.GetReference() for fp in self.current_display_footprints}
            new_refs = set(currently_selected.keys()) - existing_refs
            
            if new_refs:
                # Add new components to list
                new_footprints = [currently_selected[ref] for ref in new_refs]
                all_footprints = list(self.current_display_footprints) + new_footprints
                
                # Sort and update
                all_footprints.sort(key=lambda fp: DataExtractor.natural_sort_key(fp.GetReference()))
                self._update_footprint_list_display(all_footprints)
                
                # Update status
                added_str = ", ".join(sorted(new_refs, key=DataExtractor.natural_sort_key))
                self.status_text.SetLabel(f"Added: {added_str}")
                
        except Exception as e:
            # Silently handle errors during auto-refresh
            pass

    def OnClearList(self, event):
        """Clear the component list."""
        self.current_display_footprints = []
        self._update_footprint_list_display([])
        self.last_known_selection = set()
        self.status_text.SetLabel("List cleared.")

    def _update_footprint_list_display(self, footprints_list):
        self.InvalidatePreview(None)
        self.footprint_list_ctrl.DeleteAllItems()
        self.current_display_footprints = list(footprints_list)
        
        for i, fp in enumerate(self.current_display_footprints):
            self.footprint_list_ctrl.InsertItem(i, fp.GetReference())
            self.footprint_list_ctrl.SetItem(i, 1, fp.GetValue())
        
        self.details_text.SetValue("")

    def InvalidatePreview(self, event):
        """Make reviewed exports unavailable as soon as their inputs change."""
        if self._pin_review:
            self._pin_review.clear()
        self.preview_data = {}
        self.preview_footprints = []
        self.preview_rows = []
        self.preview_html = ""
        if hasattr(self, "pin_preview"):
            self.pin_preview.DeleteAllItems()
            self.preview_summary.SetLabel("Inputs changed. Preview the extraction again before exporting.")
            self.export_selected_btn.Enable(False)
        if hasattr(self, "connector_summary"):
            self.connector_summary.SetLabel("Inputs changed. Preview pins on the Extract Pins tab again.")
            if self.connector_webview is not None:
                self.connector_webview.SetPage("<!doctype html><title>Preview changed</title><p>Preview the extraction again.</p>")
        if event is not None:
            event.Skip()

    def OnRefreshSelection(self, event):
        newly_selected = selected_footprints(self.board)
        self._update_footprint_list_display(newly_selected)
        self.status_text.SetLabel(f"Found {len(self.current_display_footprints)} components.")

    def OnListItemSelected(self, event):
        idx = event.GetIndex()
        if idx < 0 or idx >= len(self.current_display_footprints):
            return
        
        fp = self.current_display_footprints[idx]
        pos = fp.GetPosition()
        rot = fp.GetOrientation()
        
        details = f"Reference: {fp.GetReference()}\n"
        details += f"Value: {fp.GetValue()}\n"
        details += f"Footprint: {fp.GetFPID()}\n"
        details += f"Layer: {fp.GetLayerName()}\n"
        details += f"Position: ({pos.x/1e6:.2f}mm, {pos.y/1e6:.2f}mm)\n"
        details += f"Rotation: {rot.AsDegrees():.1f}°\n"
        
        conn_type = self.extractor.get_footprint_property(fp, "connector-type")
        if conn_type:
            details += f"Connector Type: {conn_type}\n"
        
        details += f"\nPins: {len(list(fp.Pads()))}"
        self.details_text.SetValue(details)

        try:
            fp.SetSelected()
            pcbnew.Refresh()
            self.status_text.SetLabel(f"Selected {fp.GetReference()} on the PCB.")
        except Exception:
            pass

    def OnConnectorPreset(self, event):
        self.ref_filter.SetValue("J*")
        self.source_mode.SetSelection(1)
        self.OnPreviewExtraction(event)

    def _resolve_extract_scope(self):
        selected = {fp.GetReference(): fp for fp in self.current_display_footprints}
        pattern = self.ref_filter.GetValue().strip()
        matched = {
            fp.GetReference(): fp for fp in self._get_footprints_by_pattern(pattern)
        } if pattern else {}
        mode = self.source_mode.GetSelection()
        if mode == 0:
            footprints = selected
        elif mode == 1:
            footprints = matched
        else:
            footprints = dict(selected)
            footprints.update(matched)
        return sorted(footprints.values(), key=lambda fp: DataExtractor.natural_sort_key(fp.GetReference()))

    def OnPreviewExtraction(self, event):
        self._invalidate_diagram()
        selected_ids = {fp.m_Uuid.AsString() for fp in self.current_display_footprints}
        current = self.extractor.refresh_footprints()
        self._update_footprint_list_display([fp for fp in current if fp.m_Uuid.AsString() in selected_ids])
        footprints = self._resolve_extract_scope()
        self.pin_preview.DeleteAllItems()
        self.preview_rows = []
        self.preview_footprints = footprints
        self.preview_data = self.extractor.extract_footprint_data(
            footprints,
            ignore_unconnected=self.ignore_unconnected_cb.IsChecked(),
            ignore_power_nets=self.ignore_power_cb.IsChecked(),
            value_filter=self.value_filter_ctrl.GetValue().strip() or None,
            net_filter=self.net_filter_ctrl.GetValue().strip() or None,
            sort_pins_by_net_type=self.sort_by_type_cb.IsChecked(),
            include_pad_uuids=True,
        )
        for ref, component in self.preview_data.items():
            value = component.get("general_properties", {}).get("Value", "")
            for pin in component.get("pins", []):
                row = {
                    "Reference": ref,
                    "Value": value,
                    "Pad": pin.get("Pad Name/Number", ""),
                    "pad_uuid": pin.pop("pad_uuid", ""),
                    "Function": pin.get("Pin Function", ""),
                    "Net": pin.get("Net Name", ""),
                    "Type": pin.get("Net Type", ""),
                }
                self.preview_rows.append(row)
                index = self.pin_preview.InsertItem(self.pin_preview.GetItemCount(), row["Reference"])
                for column, key in enumerate(("Value", "Pad", "Function", "Net", "Type"), 1):
                    self.pin_preview.SetItem(index, column, str(row[key]))
        count = len(self.preview_rows)
        self.preview_html = render_connector_report(
            self.preview_data,
            {fp.GetReference(): fp for fp in self.preview_footprints},
        )
        shared_count = len(common_net_rows(self.preview_data))
        self.connector_summary.SetLabel(
            f"{len(self.preview_data)} components · {count} pins · {shared_count} nets shared by multiple components. "
            "Export interactive HTML to cross-highlight matching nets."
        )
        if self.connector_webview is not None:
            self.connector_webview.SetPage(self.preview_html)
        self.export_selected_btn.Enable(count > 0)
        self.preview_summary.SetLabel(
            f"Preview: {count} pin rows from {len(self.preview_data)} components; {shared_count} common nets. "
            "Double-click a row to select its exact pad in PCB Editor."
            if count else
            "No rows match this scope. Adjust the source or filters and preview again."
        )
        if self._pin_review:
            self._pin_review.review(footprints)
        self.status_text.SetLabel(f"Previewed {count} pin rows; the PCB was not changed.")

    def OnViewConnectorTables(self, event):
        if not self.preview_data:
            self.OnPreviewExtraction(event)
        self.notebook.SetSelection(self.notebook.FindPage(self.connector_panel))

    def OnPreviewRowActivated(self, event):
        index = event.GetIndex()
        if index < 0 or index >= len(self.preview_rows):
            return
        row = self.preview_rows[index]
        try:
            pad_id = row.get("pad_uuid")
            if not pad_id:
                raise ValueError("This row has no pad UUID. Preview the current PCB again.")
            if getattr(pcbnew, "_wayricad_ipc", False):
                from wayricad_runtime.analysis_selection import select_origin
                select_origin(self.board.GetFileName(), [pad_id], focus=True, launch_context=self._origin_context)
            else:
                pad = self.board.ResolveItem(pcbnew.KIID(pad_id), True)
                if pad is None or pad.GetClass() != "PAD":
                    raise ValueError("The previewed pad was removed. Preview the current PCB again.")
                for item in pcbnew.GetCurrentSelection():
                    item.ClearSelected()
                pad.SetSelected()
                pcbnew.Refresh()
            self.net_action_combo.SetValue(row.get("Net", ""))
            self.status_text.SetLabel(f"PCB selection: {row['Reference']} pad {row['Pad']} on {row['Net'] or 'no net'}.")
        except Exception as exc:
            self.status_text.SetLabel(f"Could not update PCB selection: {exc}")

    def OnExportPreview(self, event):
        if not self.preview_data:
            wx.MessageBox("Create a preview first.", "Preview required", wx.OK | wx.ICON_INFORMATION)
            return
        choices = ("Interactive HTML (.html)", "CSV (.csv)", "Markdown (.md)")
        with wx.SingleChoiceDialog(self, "Choose an export format for the reviewed rows.", "Export Preview", choices) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            if dialog.GetSelection() == 0:
                self._save_file(self.preview_html, "HTML", "wayricad_pin_report.html")
            elif dialog.GetSelection() == 1:
                content = CSVFormatter().format_component_data(self.preview_data)
                self._save_file(content, "CSV", "wayricad_pin_preview.csv")
            else:
                content = MarkdownFormatter(highlight_nets=self.highlight_nets_cb.IsChecked()).format_component_data(self.preview_data)
                self._save_file(content, "Markdown", "wayricad_pin_preview.md")

    def OnRemoveSelectedFromList(self, event):
        idx = self.footprint_list_ctrl.GetFirstSelected()
        if idx != wx.NOT_FOUND and idx < len(self.current_display_footprints):
            del self.current_display_footprints[idx]
            self._update_footprint_list_display(self.current_display_footprints)

    def _get_footprints_by_pattern(self, pattern: str):
        """Get footprints matching pattern(s)."""
        patterns = [p.strip() for p in pattern.split(',') if p.strip()]
        result = []
        for p in patterns:
            result.extend(self.extractor.get_footprints_by_reference_pattern(p))
        # Remove duplicates
        seen = set()
        unique = []
        for fp in result:
            ref = fp.GetReference()
            if ref not in seen:
                seen.add(ref)
                unique.append(fp)
        return unique

    def OnExportSelected(self, event):
        if not self.current_display_footprints:
            wx.MessageBox("No components selected.", "Info", wx.OK)
            return
        self._export_footprints(self.current_display_footprints, "selected")

    def OnExportJs(self, event):
        footprints = self._get_footprints_by_pattern("J*")
        if not footprints:
            wx.MessageBox("No 'J*' components found.", "Info", wx.OK)
            return
        self._export_footprints(footprints, "connectors")

    def OnExportByPattern(self, event):
        pattern = self.ref_filter.GetValue().strip()
        if not pattern:
            wx.MessageBox("Enter a reference pattern.", "Info", wx.OK)
            return
        
        footprints = self._get_footprints_by_pattern(pattern)
        if not footprints:
            wx.MessageBox(f"No components matching '{pattern}'.", "Info", wx.OK)
            return
        self._export_footprints(footprints, pattern.replace('*', '').replace('?', ''))

    def _export_footprints(self, footprints, name_prefix):
        """Export footprint data to CSV and Markdown."""
        self.status_text.SetLabel("Extracting data...")
        self.progress_bar.Show()
        self.progress_bar.SetValue(25)
        wx.Yield()
        
        data = self.extractor.extract_footprint_data(
            footprints,
            ignore_unconnected=self.ignore_unconnected_cb.IsChecked(),
            ignore_power_nets=self.ignore_power_cb.IsChecked(),
            value_filter=self.value_filter_ctrl.GetValue().strip() or None,
            net_filter=self.net_filter_ctrl.GetValue().strip() or None,
            sort_pins_by_net_type=self.sort_by_type_cb.IsChecked()
        )
        
        if not data:
            wx.MessageBox("No data found after filtering.", "Info", wx.OK)
            self.progress_bar.Hide()
            return
        
        self.progress_bar.SetValue(50)
        wx.Yield()
        
        # Generate CSV
        csv_formatter = CSVFormatter()
        csv_content = csv_formatter.format_component_data(data)
        
        self.progress_bar.SetValue(75)
        wx.Yield()
        
        # Generate Markdown
        md_formatter = MarkdownFormatter(highlight_nets=self.highlight_nets_cb.IsChecked())
        md_content = md_formatter.format_component_data(data)
        
        self.progress_bar.Hide()
        
        # Save files
        self._save_file(csv_content, "CSV", f"{name_prefix}_pins.csv")
        self._save_file(md_content, "Markdown", f"{name_prefix}_pins.md")
        
        self.status_text.SetLabel("Export complete.")

    def OnExtractUniqueNets(self, event):
        footprints = list(self.preview_footprints) or self._resolve_extract_scope()
        
        if not footprints:
            wx.MessageBox("No components are in the current extraction scope.", "Info", wx.OK)
            return
        
        nets = self.extractor.extract_unique_nets(
            footprints,
            ignore_power_nets=self.ignore_power_cb.IsChecked(),
            net_filter=self.net_filter_ctrl.GetValue().strip() or None,
            sort_by_type=self.sort_by_type_cb.IsChecked()
        )
        
        if not nets:
            wx.MessageBox("No nets found.", "Info", wx.OK)
            return
        
        csv_content = "Net Name\n" + "\n".join(nets)
        self._save_file(csv_content, "CSV", "unique_nets.csv")

    # Endpoint Trace handlers
    def OnEndpointTracePreview(self, event):
        net_patterns = DataExtractor.parse_pattern_text(self.endpoint_net_patterns.GetValue())
        endpoint_patterns = DataExtractor.parse_pattern_text(self.endpoint_ref_patterns.GetValue())
        pass_patterns = DataExtractor.parse_pattern_text(self.endpoint_pass_patterns.GetValue())
        if not net_patterns or not endpoint_patterns:
            wx.MessageBox("Enter at least one net wildcard and one endpoint reference pattern.", "Trace criteria", wx.OK | wx.ICON_INFORMATION)
            return
        try:
            parser = SchematicGraphParser(board=self.board)
            parser.build()
            rows = parser.trace_matching_nets(
                net_patterns,
                endpoint_patterns,
                pass_through_patterns=pass_patterns,
                max_hops=self.endpoint_max_hops.GetValue(),
            )
        except ImportError as exc:
            wx.MessageBox(str(exc), "networkx required", wx.OK | wx.ICON_ERROR)
            return
        except Exception as exc:
            wx.MessageBox(f"Endpoint trace failed: {exc}", "Trace error", wx.OK | wx.ICON_ERROR)
            return

        self.endpoint_rows = rows
        self.endpoint_preview.DeleteAllItems()
        role_names = {
            "active": "IC / active",
            "connector": "Connector",
            "passive": "Passive",
            "testpoint": "Test point",
            "component": "Component",
        }
        for row in rows:
            endpoint = f'{row.get("Endpoint Reference", "")}.{row.get("Endpoint Pin", "")}'
            index = self.endpoint_preview.InsertItem(self.endpoint_preview.GetItemCount(), str(row.get("Label Net", "")))
            values = (
                endpoint,
                role_names.get(str(row.get("Endpoint Kind", "")), str(row.get("Endpoint Kind", ""))),
                row.get("Endpoint Value", ""),
                row.get("Pin Function", ""),
                row.get("Terminal Net", ""),
                row.get("Intermediate Components", ""),
                row.get("Path", ""),
                row.get("Hop Count", 0),
            )
            for column, value in enumerate(values, 1):
                self.endpoint_preview.SetItem(index, column, str(value))
        matched_nets = {row.get("Label Net", "") for row in rows}
        if rows:
            self.endpoint_summary.SetLabel(
                f"Resolved {len(rows)} endpoint pins from {len(matched_nets)} matching labels. "
                "Double-click a row to highlight the original labeled net."
            )
            self.status_text.SetLabel(f"Resolved {len(rows)} software/harness endpoint records.")
        else:
            self.endpoint_summary.SetLabel(
                "No selected endpoints were reachable. Check the net suffix, endpoint refs, and Trace through refs patterns."
            )
            self.status_text.SetLabel("No endpoint traces matched the current criteria.")

    def OnEndpointTraceRowActivated(self, event):
        index = event.GetIndex()
        if 0 <= index < len(self.endpoint_rows):
            net_name = str(self.endpoint_rows[index].get("Label Net", ""))
            self.net_action_combo.SetValue(net_name)
            self._highlight_net(net_name)

    def OnEndpointTraceExport(self, format_name):
        if not self.endpoint_rows:
            wx.MessageBox("Preview an endpoint map before exporting.", "Preview required", wx.OK | wx.ICON_INFORMATION)
            return
        headers = (
            "Label Net", "Matched Pattern", "Endpoint Reference", "Endpoint Pattern",
            "Endpoint Value", "Endpoint Kind", "Endpoint Pin", "Pin Function",
            "Terminal Net", "Intermediate Components", "Path", "Hop Count",
        )
        if format_name == "csv":
            stream = StringIO()
            writer = csv.DictWriter(stream, fieldnames=headers, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(self.endpoint_rows)
            self._save_file(stream.getvalue(), "CSV", "wayricad_endpoint_trace.csv")
            return
        lines = ["# WayriCAD Label Endpoint Map", "", "| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
        for row in self.endpoint_rows:
            values = [str(row.get(header, "")).replace("|", "\\|").replace("\n", " ") for header in headers]
            lines.append("| " + " | ".join(values) + " |")
        self._save_file("\n".join(lines) + "\n", "Markdown", "wayricad_endpoint_trace.md")

    # Controller-to-connector mapping handlers
    def OnControllerMapUseSelection(self, event):
        selected = sorted(
            (
                fp.GetReference()
                for fp in selected_footprints(self.board)
            ),
            key=DataExtractor.natural_sort_key,
        )
        if not selected:
            wx.MessageBox(
                "Select controller/IC and connector footprints in PCB Editor first.",
                "PCB selection",
                wx.OK | wx.ICON_INFORMATION,
            )
            return
        connector_prefixes = ("J", "P", "CON", "X")
        connectors = [ref for ref in selected if ref.upper().startswith(connector_prefixes)]
        sources = [ref for ref in selected if ref not in connectors]
        if sources:
            self.map_source_refs.SetValue(",".join(sources))
        if connectors:
            self.map_connector_refs.SetValue(",".join(connectors))
        self.status_text.SetLabel(
            f"Controller-map scope updated from {len(selected)} selected footprints."
        )

    def OnControllerMapPreview(self, event):
        source_patterns = DataExtractor.parse_pattern_text(self.map_source_refs.GetValue())
        connector_patterns = DataExtractor.parse_pattern_text(self.map_connector_refs.GetValue())
        if not source_patterns or not connector_patterns:
            wx.MessageBox(
                "Enter at least one controller/source and connector reference pattern.",
                "Mapping scope",
                wx.OK | wx.ICON_INFORMATION,
            )
            return
        rule_text = self.map_passive_rules.GetValue()
        if self.map_active_rules.GetValue().strip():
            rule_text += "\n" + self.map_active_rules.GetValue()
        try:
            rules = parse_traversal_rules(rule_text)
            parser = SchematicGraphParser(board=self.board)
            parser.build()
            mapper = ControllerConnectorMapper(parser)
            rows = mapper.trace(
                source_patterns,
                connector_patterns,
                rules,
                include_conditional=self.map_include_active.IsChecked(),
                include_ambiguous=self.map_include_ambiguous.IsChecked(),
                max_component_hops=self.map_max_hops.GetValue(),
                max_paths=self.map_max_paths.GetValue(),
            )
        except ImportError as exc:
            wx.MessageBox(str(exc), "networkx required", wx.OK | wx.ICON_ERROR)
            return
        except ValueError as exc:
            wx.MessageBox(str(exc), "Invalid pin-pair rule", wx.OK | wx.ICON_ERROR)
            return
        except Exception as exc:
            wx.MessageBox(f"Controller map failed: {exc}", "Mapping error", wx.OK | wx.ICON_ERROR)
            return

        self.controller_map_rows = rows
        self.controller_map_preview.DeleteAllItems()
        for row in rows:
            index = self.controller_map_preview.InsertItem(
                self.controller_map_preview.GetItemCount(),
                str(row.get("Source Reference", "")),
            )
            values = (
                row.get("Source Pin", ""),
                row.get("Source Pin Function", ""),
                row.get("Source Net", ""),
                row.get("Connector Reference", ""),
                row.get("Connector Pin", ""),
                row.get("Connector Net", ""),
                row.get("Inline Components", ""),
                row.get("Pin Transitions", ""),
                row.get("Status", ""),
                row.get("Confidence", ""),
                row.get("Ordered Path", ""),
            )
            for column, value in enumerate(values, 1):
                self.controller_map_preview.SetItem(index, column, str(value))

        statuses = {}
        for row in rows:
            status = str(row.get("Status", "Unknown"))
            statuses[status] = statuses.get(status, 0) + 1
        status_text = ", ".join(f"{key}: {value}" for key, value in sorted(statuses.items()))
        diagnostics = " ".join(mapper.last_diagnostics)
        if rows:
            self.controller_map_summary.SetLabel(
                f"{len(rows)} routes. {status_text}. Double-click a row to highlight its source net. "
                f"{diagnostics}".strip()
            )
        else:
            self.controller_map_summary.SetLabel(
                "No routes matched. Verify endpoint scope, exact pin numbers/functions, active-path opt-in, "
                f"and route limits. {diagnostics}".strip()
            )
        self.status_text.SetLabel(f"Controller map preview: {len(rows)} auditable routes.")

    def OnControllerMapRowActivated(self, event):
        index = event.GetIndex()
        if 0 <= index < len(self.controller_map_rows):
            net_name = str(self.controller_map_rows[index].get("Source Net", ""))
            self.net_action_combo.SetValue(net_name)
            self._highlight_net(net_name)

    def OnControllerMapExport(self, format_name):
        if not self.controller_map_rows:
            wx.MessageBox(
                "Preview a controller map before exporting.",
                "Preview required",
                wx.OK | wx.ICON_INFORMATION,
            )
            return
        if format_name == "md":
            self._save_file(
                rows_to_markdown(self.controller_map_rows),
                "Markdown",
                "wayricad_controller_connector_map.md",
            )
            return
        headers = [key for key in self.controller_map_rows[0] if not key.startswith("_")]
        stream = StringIO()
        writer = csv.DictWriter(stream, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(self.controller_map_rows)
        self._save_file(
            stream.getvalue(),
            "CSV",
            "wayricad_controller_connector_map.csv",
        )

    # Signal Flow handlers
    def _signal_flow_rows(self):
        src_pattern = self.source_pattern.GetValue().strip()
        dst_pattern = self.dest_pattern.GetValue().strip()
        sources = [fp.GetReference() for fp in self._get_footprints_by_pattern(src_pattern)]
        destinations = [fp.GetReference() for fp in self._get_footprints_by_pattern(dst_pattern)]
        if not sources or not destinations:
            return [], sources, destinations
        kwargs = {
            "include_intermediates": self.sf_include_intermediates.IsChecked(),
            "include_power": self.sf_include_power.IsChecked(),
        }
        if self.sf_consolidate.IsChecked():
            rows = self.analyzer.summarize_source_destination_table(sources, destinations, **kwargs)
        else:
            rows = self.analyzer.generate_rich_source_destination_table(sources, destinations, **kwargs)
            for row in rows:
                row["Connection Count"] = 1
                row["Source Endpoint"] = f'{row.get("Source Reference", "")}.{row.get("Source Pin", "")}'
                row["Destination Endpoint"] = f'{row.get("Destination Reference", "")}.{row.get("Destination Pin", "")}'
        return rows, sources, destinations

    def OnSignalFlowPreview(self, event):
        src_pattern = self.source_pattern.GetValue().strip()
        dst_pattern = self.dest_pattern.GetValue().strip()
        
        if not src_pattern or not dst_pattern:
            wx.MessageBox("Enter source and destination patterns.", "Info", wx.OK)
            return
        
        data, sources, destinations = self._signal_flow_rows()
        if not sources or not destinations:
            wx.MessageBox("No matching components found.", "Info", wx.OK)
            return
        self.sf_rows = data
        self.sf_preview.DeleteAllItems()
        if not data:
            self.sf_summary.SetLabel("No complete source-to-destination routes matched the current scope and net rules.")
            self.status_text.SetLabel("No matching connections found between source and destination.")
            return
        for entry in data:
            source_label = str(entry.get("Source Reference", ""))
            if entry.get("Source Value"):
                source_label += f' | {entry.get("Source Value")}'
            destination_label = str(entry.get("Destination Reference", ""))
            if entry.get("Destination Value"):
                destination_label += f' | {entry.get("Destination Value")}'
            index = self.sf_preview.InsertItem(self.sf_preview.GetItemCount(), source_label)
            values = (
                entry.get("Source Pin", ""), entry.get("Net Name", ""),
                entry.get("Net Type", ""), entry.get("Protocol", ""),
                entry.get("Intermediates", ""), destination_label,
                entry.get("Destination Pin", ""), entry.get("Path", ""),
                entry.get("Connection Count", 1),
            )
            for column, value in enumerate(values, 1):
                self.sf_preview.SetItem(index, column, str(value))
        unique_nets = {row.get("Net Name", "") for row in data}
        power_routes = sum(1 for row in data if row.get("Net Type") != "signal")
        self.sf_summary.SetLabel(
            f"{len(data)} routes across {len(unique_nets)} nets; {power_routes} power/ground routes. "
            "Double-click a route to highlight its net in PCB Editor."
        )
        self.status_text.SetLabel(f"Previewed {len(data)} explicit source-to-destination routes.")

    def OnSignalFlowRowActivated(self, event):
        index = event.GetIndex()
        if 0 <= index < len(self.sf_rows):
            net_name = str(self.sf_rows[index].get("Net Name", ""))
            self.net_action_combo.SetValue(net_name)
            self._highlight_net(net_name)

    def OnSignalFlowExport(self, format_type):
        src_pattern = self.source_pattern.GetValue().strip()
        dst_pattern = self.dest_pattern.GetValue().strip()
        
        data, _sources, _destinations = self._signal_flow_rows()
        
        if not data:
            wx.MessageBox("No data to export.", "Info", wx.OK)
            return
        
        if format_type == 'svg':
            content = self.diagram_gen.generate_rich_signal_flow_diagram(
                data, title=f"Signal Flow: {src_pattern} to {dst_pattern}"
            )
            self._save_file(content, "SVG", "signal_flow.svg")
        else:
            formatter = get_formatter(format_type)
            content = formatter.format_signal_flow(data)
            ext = 'md' if format_type == 'md' else format_type
            self._save_file(content, format_type.upper(), f"signal_flow.{ext}")

    # IC Chart handlers
    def OnICChartPreview(self, event):
        ic_ref = self.ic_combo.GetValue().strip()
        if not ic_ref:
            wx.MessageBox("Select an IC.", "Info", wx.OK)
            return
        
        data = self.analyzer.generate_ic_signal_chart(
            ic_ref,
            include_power_nets=self.ic_include_power.IsChecked()
        )
        
        self.ic_rows = data
        self.ic_preview.DeleteAllItems()
        if not data:
            self.ic_summary.SetLabel(f"No connection rows found for {ic_ref} with the current power-net option.")
            self.status_text.SetLabel(f"No connection rows found for {ic_ref}.")
            return
        for entry in data:
            index = self.ic_preview.InsertItem(self.ic_preview.GetItemCount(), str(entry.get("IC Pin", "")))
            values = (
                entry.get("Net Name", ""), entry.get("Net Type", ""),
                entry.get("Protocol", ""), entry.get("Destination Reference", ""),
                entry.get("Destination Pin", ""), entry.get("Destination Value", ""),
            )
            for column, value in enumerate(values, 1):
                self.ic_preview.SetItem(index, column, str(value))
        ic_fp = self.extractor.get_footprint_by_reference(ic_ref)
        ic_value = ic_fp.GetValue() if ic_fp else ""
        self.current_ic_svg = self.diagram_gen.generate_ic_signal_chart(ic_ref, ic_value, data)
        self.ic_visual_preview.SetSVG(self.current_ic_svg)
        unique_nets = {row.get("Net Name", "") for row in data}
        destinations = {row.get("Destination Reference", "") for row in data if row.get("Destination Reference") != "N/C"}
        self.ic_summary.SetLabel(
            f"{ic_ref}: {len(unique_nets)} nets to {len(destinations)} destination components. "
            "Double-click a row to highlight the net."
        )
        self.status_text.SetLabel(f"Generated the table and visual flow chart for {ic_ref}.")

    def OnICChartRowActivated(self, event):
        index = event.GetIndex()
        if 0 <= index < len(self.ic_rows):
            net_name = str(self.ic_rows[index].get("Net Name", ""))
            self.net_action_combo.SetValue(net_name)
            self._highlight_net(net_name)

    def OnICChartExport(self, format_type):
        ic_ref = self.ic_combo.GetValue().strip()
        if not ic_ref:
            return
        
        data = self.analyzer.generate_ic_signal_chart(
            ic_ref,
            include_power_nets=self.ic_include_power.IsChecked()
        )
        
        if not data:
            wx.MessageBox("No data to export.", "Info", wx.OK)
            return
        
        if format_type == 'svg':
            ic_fp = self.extractor.get_footprint_by_reference(ic_ref)
            ic_value = ic_fp.GetValue() if ic_fp else ""
            content = self.diagram_gen.generate_ic_signal_chart(
                ic_ref, ic_value, data
            )
            self._save_file(content, "SVG", f"{ic_ref}_chart.svg")
        else:
            formatter = get_formatter(format_type)
            content = formatter.format_signal_flow(data)
            ext = 'md' if format_type == 'md' else format_type
            self._save_file(content, format_type.upper(), f"{ic_ref}_chart.{ext}")

    # Diagram handlers
    def _invalidate_diagram(self, event=None):
        self.current_diagram_svg = ""
        self.current_diagram_html = ""
        self.diagram_preview.SetSVG("")
        self.export_diagram_btn.Enable(False)
        self.export_interface_btn.Enable(False)
        is_interface = self.diagram_mode.GetSelection() == 3
        self.diagram_center.Enable(is_interface)
        self.diagram_protocols.Enable(is_interface)
        self.diagram_summary.SetLabel("Inputs changed. Refresh the visual preview before exporting.")
        if event is not None:
            event.Skip()

    def OnUseExtractionForInterfaceDiagram(self, event):
        if not self.preview_data:
            self.OnPreviewExtraction(event)
        refs = list(self.preview_data)
        if not refs:
            wx.MessageBox("Select components and preview their pins first.", "No diagram scope", wx.OK | wx.ICON_INFORMATION)
            return
        self.diagram_refs.SetValue(",".join(refs))
        self.diagram_mode.SetSelection(3)
        self.diagram_center.Enable(True)
        self.diagram_protocols.Enable(True)
        self.diagram_center.SetValue(next((ref for ref in refs if ref.upper().startswith("U")), refs[0]))
        self.notebook.SetSelection(self.notebook.FindPage(self.diagram_panel))
        self.OnDiagramPreview(event)

    def OnUseExtractionForDiagram(self, event):
        refs = list(self.preview_data)
        if not refs:
            wx.MessageBox("Create an extraction preview first.", "Preview required", wx.OK | wx.ICON_INFORMATION)
            return
        self.diagram_refs.SetValue(",".join(refs))
        self.OnDiagramPreview(event)

    def _diagram_flow_rows(self, refs):
        if len(refs) == 1:
            rows = self.analyzer.generate_ic_signal_chart(refs[0], include_power_nets=True)
            return [{
                "Source Reference": refs[0],
                "Source Pin": row.get("IC Pin", ""),
                "Net Name": row.get("Net Name", ""),
                "Destination Reference": row.get("Destination Reference", ""),
                "Destination Value": row.get("Destination Value", ""),
                "Destination Pin": row.get("Destination Pin", ""),
                "Is Power Net": row.get("Is Power Net", "No"),
            } for row in rows]

        rows = self.analyzer.generate_source_destination_table(refs, refs)
        if not rows:
            rows = []
            for ref in refs:
                for row in self.analyzer.generate_ic_signal_chart(ref, include_power_nets=True):
                    rows.append({
                        "Source Reference": ref,
                        "Source Pin": row.get("IC Pin", ""),
                        "Net Name": row.get("Net Name", ""),
                        "Destination Reference": row.get("Destination Reference", ""),
                        "Destination Value": row.get("Destination Value", ""),
                        "Destination Pin": row.get("Destination Pin", ""),
                        "Is Power Net": row.get("Is Power Net", "No"),
                    })
        return rows

    def OnDiagramPreview(self, event):
        self._invalidate_diagram()
        patterns = self.diagram_refs.GetValue().strip()
        footprints = self._get_footprints_by_pattern(patterns) if patterns else list(self.preview_footprints)
        refs = [fp.GetReference() for fp in footprints]
        if not refs:
            wx.MessageBox("Select components or enter reference patterns first.", "No diagram scope", wx.OK | wx.ICON_INFORMATION)
            return

        mode = self.diagram_mode.GetSelection()
        if mode == 3:
            center_ref = self.diagram_center.GetValue().strip() or next((ref for ref in refs if ref.upper().startswith("U")), refs[0])
            if center_ref not in refs:
                wx.MessageBox("The center IC must be included in the component scope.", "Choose center IC", wx.OK | wx.ICON_INFORMATION)
                return
            try:
                overrides = {}
                for line in self.diagram_protocols.GetValue().replace(",", "\n").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    if "=" not in line:
                        raise ValueError("Use NET_PATTERN=Protocol for each override.")
                    pattern, label = (part.strip() for part in line.split("=", 1))
                    if not pattern or not label:
                        raise ValueError("Use NET_PATTERN=Protocol for each override.")
                    overrides[pattern] = label
                data = self.extractor.extract_footprint_data(
                    footprints, ignore_unconnected=False, ignore_power_nets=False)
                self.current_diagram_svg = render_interface_svg(data, center_ref=center_ref,
                    protocol_overrides=overrides, title=f"{center_ref} pin-to-pin interfaces")
                self.current_diagram_html = render_interface_html(data, center_ref=center_ref,
                    protocol_overrides=overrides, title=f"{center_ref} pin-to-pin interfaces")
                nets = interface_net_rows(data, protocol_overrides=overrides)
            except (ValueError, IndexError) as exc:
                wx.MessageBox(str(exc), "Interface diagram", wx.OK | wx.ICON_WARNING)
                return
            self.diagram_preview.SetSVG(self.current_diagram_svg)
            self.export_diagram_btn.Enable(True)
            self.export_interface_btn.Enable(True)
            self.diagram_summary.SetLabel(
                f"{center_ref} · {len(refs)} selected components · {len(nets)} nets in scope. "
                "Click a lane to highlight its PCB net. Export HTML for search and pin-to-pin tables. "
                "Links are exact shared nets, not inferred signal direction."
            )
            self.status_text.SetLabel("Rendered pin-to-pin interface diagram from selected PCB pad/net data.")
            return

        self.current_diagram_html = ""
        self.export_interface_btn.Enable(False)
        rows = self._diagram_flow_rows(refs)
        filtered = []
        for row in rows:
            net_type = self.extractor.classify_net(row.get("Net Name", ""))
            is_power = net_type != "signal"
            row["Net Type"] = net_type
            row["Is Power Net"] = "Yes" if is_power else "No"
            if mode == 1 and is_power:
                continue
            if mode == 2 and not is_power:
                continue
            filtered.append(row)

        scope_label = f"{', '.join(refs[:6])}{'...' if len(refs) > 6 else ''}"
        if mode == 2:
            self.power_tree_result = PowerTreeAnalyzer(self.extractor).analyze()
            self.current_diagram_svg = generate_power_tree_svg(
                self.power_tree_result,
                title="Board Power Flow",
            )
            diagram_detail = (
                f"board-level {len(self.power_tree_result['nodes'])} rails, "
                f"{len(self.power_tree_result['edges'])} directed conversion/filter paths, and "
                f"{len(self.power_tree_result['issues'])} findings"
            )
        else:
            labels = ("System Connectivity", "Signal Topology")
            self.current_diagram_svg = self.diagram_gen.generate_signal_flow_diagram(
                filtered,
                title=f"{labels[mode]}: {scope_label}",
            )
            unique_nets = {row.get("Net Name", "") for row in filtered if row.get("Net Name", "")}
            diagram_detail = f"{len(unique_nets)} unique net lanes across {len(refs)} components"
        self.diagram_preview.SetSVG(self.current_diagram_svg)
        self.export_diagram_btn.Enable(bool(self.current_diagram_svg))
        self.diagram_summary.SetLabel(
            f"Preview: {diagram_detail}. Mouse wheel zooms; drag empty space to pan; click a net lane to highlight it."
        )
        self.status_text.SetLabel(f"Rendered {self.diagram_mode.GetStringSelection().lower()} in the native preview.")

    def _diagram_net_selected(self, net_name):
        self.net_action_combo.SetValue(net_name)
        self._highlight_net(net_name)

    def OnExportDiagramPreview(self, event):
        if not self.current_diagram_svg:
            wx.MessageBox("Refresh the visual preview first.", "Preview required", wx.OK | wx.ICON_INFORMATION)
            return
        self._save_file(self.current_diagram_svg, "SVG", "wayricad_block_diagram.svg")

    def OnExportInterfaceDiagram(self, event):
        if not self.current_diagram_html:
            wx.MessageBox("Build a pin-to-pin interface preview first.", "Preview required", wx.OK | wx.ICON_INFORMATION)
            return
        self._save_file(self.current_diagram_html, "HTML", "wayricad_pin_interfaces.html")

    def _save_file(self, content, format_name, default_name):
        """Show save dialog and write file."""
        wildcard = f"{format_name} files (*.{default_name.split('.')[-1]})|*.{default_name.split('.')[-1]}"
        
        with wx.FileDialog(
            self, f"Save {format_name}",
            wildcard=wildcard,
            defaultFile=default_name,
            defaultDir=os.path.dirname(self.board.GetFileName()),
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT
        ) as dlg:
            if dlg.ShowModal() == wx.ID_CANCEL:
                return
            
            path = dlg.GetPath()
            try:
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(content)
                wx.MessageBox(f"Saved: {path}", "Success", wx.OK | wx.ICON_INFORMATION)
            except Exception as e:
                wx.MessageBox(f"Error: {e}", "Error", wx.OK | wx.ICON_ERROR)
