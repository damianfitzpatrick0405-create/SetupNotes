import adsk.core, adsk.cam, traceback, os

CMD_ID = 'setupNoteCmd'
handlers = []

HOLD_OPTIONS = (
    'SET IN VICE HARD JAWS',
    'SET IN VICE SOFT JAWS',
    'FIXTURE PLATE',
    'STRAP TO ANGLE PLATE',
    'STRAP TO TABLE',
)
HOLD_DEFAULT = 'SET IN VICE HARD JAWS'
HOLD_WITH_PARALLELS = ('SET IN VICE HARD JAWS',)

PAR_NONE = 'NONE'
PAR_OPTIONS = (
    PAR_NONE,
    '1.6875 THIN', '1.625', '1.5625 THIN', '1.5', '1.4375 THIN', '1.375',
    '1.3125 THIN', '1.25', '1.1875 THIN', '1.125', '1.0625 THIN', '1.',
    '.9375 THIN', '.8750', '.8125 THIN', '.750', '.6875 THIN', '.625',
    '.5625 THIN', '.5',
)
PAR_DEFAULT = '1.625'
SHOW, SKIP = 'SHOW', 'SKIP'
STYPE_OPTIONS = ('BOX', 'ROUND BAR', 'TUBE', 'FROM SOLID', 'FROM PRECEDING SETUP', SKIP)
last_par = [PAR_DEFAULT]
THRU_ABOVE = 3  # more offsets than this print as 'G54 THRU G59'

# Fusion box point names (wcs_origin_boxPoint):
#   '<level> N'       corners: 1 = X- Y-, 2 = X+ Y-, 3 = X- Y+, 4 = X+ Y+
#   '<level> side N'  edges:   1 = Y-,    2 = X+,    3 = Y+,    4 = X-
#   '<level> center'  center of that level
#   'center'          center of the whole box
# <level> is top, middle or bottom.
XC, YC = 'X CENTER', 'Y CENTER'
CORNERS = {1: ('X-SIDE', 'Y-SIDE'), 2: ('X+SIDE', 'Y-SIDE'),
           3: ('X-SIDE', 'Y+SIDE'), 4: ('X+SIDE', 'Y+SIDE')}
SIDES = {1: (XC, 'Y-SIDE'), 2: ('X+SIDE', YC),
         3: (XC, 'Y+SIDE'), 4: ('X-SIDE', YC)}
LEVELS = {'top': 'Z+SIDE', 'middle': 'Z CENTER', 'center': 'Z CENTER', 'bottom': 'Z-SIDE'}
MODES = {'stockPoint': 'OF STOCK', 'modelPoint': 'OF PART'}

def fmt(cm):
    return ('%.4f' % (cm / 2.54)).rstrip('0')

def pv(s, n):
    return s.parameters.itemByName(n).value.value

def box_point_note(point):
    parts = str(point).lower().split()
    if not parts or parts[0] not in LEVELS:
        return None
    z = LEVELS[parts[0]]
    rest = parts[1:]
    try:
        if not rest or rest == ['center']:
            x, y = XC, YC
        elif rest[0] == 'side':
            x, y = SIDES[int(rest[1])]
        else:
            x, y = CORNERS[int(rest[0])]
    except (KeyError, ValueError, IndexError):
        return None
    return x + ' ' + y + ' ' + z

def origin_note(s):
    suffix = MODES.get(str(pv(s, 'wcs_origin_mode')))
    if not suffix:
        return 'ORIGIN SEE SETUP'
    note = box_point_note(pv(s, 'wcs_origin_boxPoint'))
    if not note:
        return 'ORIGIN SEE SETUP'
    return note + ' ' + suffix

def default_type(s):
    m = str(pv(s, 'job_stockMode')).lower()
    if 'previous' in m or 'preceding' in m:
        return 'FROM PRECEDING SETUP'
    if 'cylinder' in m:
        return 'ROUND BAR'
    if 'tube' in m:
        return 'TUBE'
    if 'solid' in m:
        return 'FROM SOLID'
    return 'BOX'

def g_code(wo):
    wo = max(int(wo), 1)
    return ('G54.1 P%d' % (wo - 5)) if wo > 5 else ('G%d' % (53 + wo))

def opt(s, n, default=None):
    p = s.parameters.itemByName(n)
    if not p:
        return default
    try:
        return p.value.value
    except:
        return default

def multi_enabled(s):
    v = opt(s, 'job_multipleWorkOffsets')
    if isinstance(v, bool):
        return v
    # Checkbox name not found: look for any boolean "multiple work..." setting.
    ps = s.parameters
    for i in range(ps.count):
        p = ps.item(i)
        n = p.name.lower()
        if n.startswith('job_') and 'multiple' in n and 'work' in n:
            try:
                v = p.value.value
            except:
                continue
            if isinstance(v, bool):
                return v
    return True  # no checkbox found, rely on the duplicate count

def multi_offsets(s):
    """Returns (count, increment) from the setup's Multiple WCS Offsets settings."""
    if not multi_enabled(s):
        return 1, 1
    count = int(opt(s, 'job_numberOfWorkDuplicates', 1) or 1)
    inc = int(opt(s, 'job_workOffsetIncrement', 1) or 1)
    if count < 2:
        return 1, 1
    return count, max(inc, 1)

def offsets_note(s):
    wo = max(int(pv(s, 'job_workOffset')), 1)
    count, inc = multi_offsets(s)
    codes = [g_code(wo + i * inc) for i in range(count)]
    if count > THRU_ABOVE and inc == 1:
        return codes[0] + ' THRU ' + codes[-1]
    return ' '.join(codes)

def stock_material(s):
    """Name of the setup's stock material, or '' if none or not supported."""
    try:
        m = s.stockMaterial
        return (m.name or '').strip() if m else ''
    except:
        return ''

def build_lines(s, hold, par, stype, show_mat=True):
    g = offsets_note(s)
    lines = ['(%s %s)' % (g, origin_note(s))]
    if stype == 'FROM SOLID':
        lines.append('(STOCK IS PROVIDED PART)')
    else:
        dx = pv(s, 'stockXHigh') - pv(s, 'stockXLow')
        dy = pv(s, 'stockYHigh') - pv(s, 'stockYLow')
        dz = pv(s, 'stockZHigh') - pv(s, 'stockZLow')
        lines.append('(STOCK IS X %s Y %s Z %s)' % (fmt(dx), fmt(dy), fmt(dz)))
    if stype and stype != SKIP:
        lines.append('(STOCK TYPE: %s)' % stype)
    mat = stock_material(s) if show_mat else ''
    if mat:
        lines.append('(STOCK MATERIAL: %s)' % mat.upper().replace('(', '[').replace(')', ']'))
    if hold:
        lines.append('(%s)' % hold.upper())
    if par and par != PAR_NONE:
        lines.append('(%s PARALLELS)' % par.upper())
    return lines

def add_dropdown(ins, cid, label, options, default):
    dd = ins.addDropDownCommandInput(cid, label, adsk.core.DropDownStyles.TextListDropDownStyle)
    for o in options:
        dd.listItems.add(o, o == default, '')
    return dd

def select(dd, name):
    for i in range(dd.listItems.count):
        it = dd.listItems.item(i)
        if it.name == name:
            if not it.isSelected:
                it.isSelected = True
            return

def chosen(ins, cid):
    it = ins.itemById(cid).selectedItem
    return it.name if it else ''

def get_cam():
    return adsk.cam.CAM.cast(adsk.core.Application.get().activeDocument.products.itemByProductType('CAMProductType'))

def get_setup(ins):
    name = chosen(ins, 'setup')
    return [x for x in get_cam().setups if x.name == name][0]

def lines_from_inputs(ins):
    return build_lines(get_setup(ins), chosen(ins, 'hold'), chosen(ins, 'par'), chosen(ins, 'stype'),
                       chosen(ins, 'mat') != SKIP)

def is_first_setup(s):
    setups = get_cam().setups
    return setups.count > 0 and setups.item(0).name == s.name

def default_stype(s):
    return default_type(s) if is_first_setup(s) else SKIP

def default_mat(s):
    return SHOW if is_first_setup(s) else SKIP

def refresh_preview(ins):
    box = ins.itemById('preview')
    try:
        box.text = '\n'.join(lines_from_inputs(ins))
    except:
        box.text = 'PREVIEW NOT AVAILABLE\n' + traceback.format_exc()

class Exec(adsk.core.CommandEventHandler):
    def notify(self, args):
        ui = adsk.core.Application.get().userInterface
        try:
            ins = args.command.commandInputs
            s = get_setup(ins)
            lines = lines_from_inputs(ins)
            inp = s.operations.createInput('manual')
            inp.parameters.itemByName('manualType').expression = "'pass-through'"
            inp.parameters.itemByName('message').value.value = '\n'.join(lines)
            op = s.operations.add(inp)
            op.name = 'SETUP NOTES'
        except:
            ui.messageBox(traceback.format_exc())

class Changed(adsk.core.InputChangedEventHandler):
    def notify(self, args):
        ui = adsk.core.Application.get().userInterface
        try:
            ins = args.firingEvent.sender.commandInputs
            cid = args.input.id
            if cid == 'par':
                p = chosen(ins, 'par')
                if p and p != PAR_NONE:
                    last_par[0] = p
            elif cid == 'hold':
                uses = chosen(ins, 'hold') in HOLD_WITH_PARALLELS
                select(ins.itemById('par'), last_par[0] if uses else PAR_NONE)
            elif cid == 'setup':
                s = get_setup(ins)
                select(ins.itemById('stype'), default_stype(s))
                select(ins.itemById('mat'), default_mat(s))
            if cid != 'preview':
                refresh_preview(ins)
        except:
            ui.messageBox(traceback.format_exc())

class Created(adsk.core.CommandCreatedEventHandler):
    def notify(self, args):
        ui = adsk.core.Application.get().userInterface
        try:
            cam = get_cam()
            if not cam or cam.setups.count == 0:
                ui.messageBox('Create a setup first.')
                return
            ins = args.command.commandInputs
            cur = [x for x in cam.setups if x.isActive]
            first = cur[0] if cur else cam.setups.item(0)
            dd = ins.addDropDownCommandInput('setup', 'Setup', adsk.core.DropDownStyles.TextListDropDownStyle)
            for s in cam.setups:
                dd.listItems.add(s.name, s.isActive, '')
            if not cur:
                dd.listItems.item(0).isSelected = True
            last_par[0] = PAR_DEFAULT
            add_dropdown(ins, 'stype', 'Stock Type', STYPE_OPTIONS, default_stype(first))
            add_dropdown(ins, 'mat', 'Stock Material', (SHOW, SKIP), default_mat(first))
            add_dropdown(ins, 'hold', 'Workholding', HOLD_OPTIONS, HOLD_DEFAULT)
            add_dropdown(ins, 'par', 'Parallels', PAR_OPTIONS, PAR_DEFAULT)
            ins.addTextBoxCommandInput('preview', 'Preview', '', 6, True)
            refresh_preview(ins)
            args.command.setDialogInitialSize(480, 340)
            for ev, h in ((args.command.execute, Exec()), (args.command.inputChanged, Changed())):
                ev.add(h)
                handlers.append(h)
        except:
            ui.messageBox(traceback.format_exc())

def run(context):
    ui = adsk.core.Application.get().userInterface
    try:
        d = ui.commandDefinitions.itemById(CMD_ID)
        if d:
            d.deleteMe()
        d = ui.commandDefinitions.addButtonDefinition(CMD_ID, 'Setup Notes', 'Adds a manual operation with setup notes',
                                                       os.path.join(os.path.dirname(os.path.abspath(__file__)), 'resources'))
        h = Created()
        d.commandCreated.add(h)
        handlers.append(h)
        panel = ui.workspaces.itemById('CAMEnvironment').toolbarPanels.itemById('CAMActionPanel')
        old = panel.controls.itemById(CMD_ID)
        if old:
            old.deleteMe()
        c = panel.controls.addCommand(d)
        c.isPromotedByDefault = True
        c.isPromoted = True
    except:
        ui.messageBox(traceback.format_exc())

def stop(context):
    ui = adsk.core.Application.get().userInterface
    panel = ui.workspaces.itemById('CAMEnvironment').toolbarPanels.itemById('CAMActionPanel')
    c = panel.controls.itemById(CMD_ID)
    if c:
        c.deleteMe()
    d = ui.commandDefinitions.itemById(CMD_ID)
    if d:
        d.deleteMe()
