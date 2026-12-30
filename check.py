#!/usr/bin/env python3
"""Check the Pong package, local Darwin boot files, Android hardware data or a QEMU boot."""
import argparse
from contextlib import closing
import gzip
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
OUT = HERE / 'build'
PANEL = 'qcom,mdss_dsi_nt37705_visionox_amoled_120hz_cmd'
WIDTH, HEIGHT, STRIDE = 1080, 2412, 1080  # GOP counts pixels, not bytes.
PAYLOAD = 0xb0000000


def require(condition, message):
    if not condition:
        raise SystemExit(f'pong: {message}')


def check_payload(dtb, regs, chosen):
    from Library import OcDuetLib

    # Checking reserved-memory alone misses the gap between the low RAM banks on Cape.
    end = PAYLOAD + OcDuetLib.PAYLOAD_MAX
    require(any(base <= PAYLOAD and end <= base + size for base, size in regs.get('/memory', [])),
            'the complete payload window must be inside one RAM bank')
    reserved = [(name, base, size) for name, entries in regs.items() if name.startswith('/reserved-memory/')
                for base, size in entries]
    offset, = struct.unpack_from('>I', dtb, 16)
    while True:
        require(offset + 16 <= len(dtb), 'incomplete FDT reservation map')
        base, size = struct.unpack_from('>QQ', dtb, offset)
        if base == 0 and size == 0:
            break
        reserved.append(('/memreserve/', base, size))
        offset += 16
    if 'linux,initrd-start' in chosen.props or 'linux,initrd-end' in chosen.props:
        require('linux,initrd-start' in chosen.props and 'linux,initrd-end' in chosen.props, 'incomplete initrd range')
        start = int.from_bytes(chosen.props['linux,initrd-start'], 'big')
        stop = int.from_bytes(chosen.props['linux,initrd-end'], 'big')
        require(stop >= start, 'invalid initrd range')
        reserved.append(('initrd', start, stop - start))
    for name, base, size in reserved:
        require(size == 0 or end <= base or base + size <= PAYLOAD, f'payload overlaps {name}')
    print(f'FDT: payload [{PAYLOAD:#x}, {end:#x}) fits Android RAM map', flush=True)


def check_clocks(source, clocks, touch):
    import qupclocks

    drivers = source / 'drivers/clk/qcom'
    gcc = (drivers / 'gcc-waipio.c').read_text()
    dispcc = (drivers / 'dispcc-waipio.c').read_text()
    require(qupclocks.branch(gcc, 'gcc_disp_ahb_clk')[0] == clocks['gcc_disp_ahb_cbcr'], 'GCC AHB differs')
    require(qupclocks.branch(dispcc, 'disp_cc_mdss_ahb_clk')[0] == clocks['dispcc_mdss_ahb_cbcr'],
            'DISPCC AHB differs')
    names = ('gcc_qupv3_wrap0_core_2x_clk', 'gcc_qupv3_wrap0_core_clk', 'gcc_qupv3_wrap_0_m_ahb_clk',
             'gcc_qupv3_wrap_0_s_ahb_clk', 'gcc_qupv3_wrap0_s4_clk')
    branches = [qupclocks.branch(gcc, name) for name in names]
    require([halt for halt, _, _ in branches[2:]] == touch['clocks'], 'SPI clocks differ')
    require({reg for _, reg, _ in branches} == {touch['vote_register']}, 'SPI vote register differs')
    require([bit for _, _, bit in branches] == touch['votes'], 'SPI vote bits differ')
    print('Android sources: GCC, DISPCC and QUP0 SE4 clocks OK', flush=True)


def check_haptic(root, motor):
    bus = root.find('/soc/i2c@88c000')
    require(bus and bus.enabled() and 'qcom,i2c-geni' in bus.compatible(), 'missing QUP SE18')
    pins = next((node for _, node in root.walk() if 'phandle' in node.props and
                 node.cell('phandle') == bus.cell('pinctrl-0')), None)
    mux = pins.child('mux') if pins else None
    require(mux and mux.string('function') == 'qup18' and
            mux.strings('pins') == [f"gpio{motor[k]}" for k in ('sda', 'scl')], 'haptic I2C pins differ')
    chip = bus.child('haptic_hv@5A') or bus.child('haptic_hv@5a')
    require(chip and chip.enabled() and 'awinic,haptic_hv' in chip.compatible() and
            chip.cell('reg') == 0x5a and chip.cell('f0_pre') == 1700, 'expected Awinic at 0x5a, 170 Hz')
    tlmm = root.find('/soc/pinctrl@f000000')
    for prop, field in [('reset-gpio', 'reset'), ('irq-gpio', 'interrupt')]:
        require(tlmm and chip.cells(prop) == [tlmm.cell('phandle'), motor[field], 0], f'haptic {prop} differs')


def check_touch(root, touch):
    # Follow the links instead of hard-coding the phandles assigned by this Android build.
    links = {n.cell('phandle'): (path, n) for path, n in root.walk() if 'phandle' in n.props}
    spi = root.find(f"/soc/spi@{touch['serial_engine']:x}")
    require(spi and spi.enabled() and spi.cell('pinctrl-0') in links, 'missing SPI pins')
    mux = links[spi.cell('pinctrl-0')][1].child('mux')
    require(mux and mux.strings('pins') == [f'gpio{pin}' for pin in touch['bus_pins']], 'SPI pins differ')
    chip = spi.child('goodix-berlin@0')
    require(chip and 'goodix,brl-d' in chip.compatible(), 'expected Goodix Berlin D')
    for prop, field in [('avdd-supply', 'analog_supply'), ('iovdd-supply', 'io_supply')]:
        require(chip.cell(prop) in links, f'missing Goodix {prop}')
        regulator, node = links[chip.cell(prop)]
        mv = touch['analog_millivolts'] if field == 'analog_supply' else 1800
        require(node.cell('qcom,init-voltage') == 1000 * mv, f'Goodix {prop} voltage differs')
        supply = root.find(regulator.rsplit('/', 1)[0])
        require(supply.string('qcom,resource-name') == touch[field], f'Goodix {prop} differs')
    display = root.find('/soc/qcom,dsi-display-primary')
    require(touch.get('io_shared') and display and display.cell('vddio-supply') == chip.cell('iovdd-supply'),
            'expected Goodix and DSI to share IOVDD')
    require(chip.cell('reg') == 0 and chip.cell('goodix,irq-flags') == 2, 'expected SPI CS0 and falling edge IRQ')
    for prop, field in [('goodix,irq-gpio', 'interrupt'), ('goodix,reset-gpio', 'reset')]:
        require(chip.cells(prop)[1:2] == [touch[field]], f'{prop} differs')
    require([chip.cell('goodix,panel-max-' + axis) for axis in 'xy'] == touch['coordinates'],
            'touch coordinates differ')


def check_reboot_reason(root, spmi):
    # BootReasonDxe in uefi-pong uses this one field before a PSCI reset.
    # Check the bus, ownership domain and nvmem link, including the DTB shipped with Mu.
    bus = root.find('/soc/qcom,spmi@c42d000')
    require(bus and bus.enabled() and bus.cell('qcom,bus-id') == spmi['bus'] == 0 and
            bus.cell('qcom,ee') == spmi['ee'] == 0, 'expected SPMI bus 0 and EE 0')
    regions = dict(zip(bus.strings('reg-names'), bus.regs(1, 1)))
    for label, key, address in [('cnfg', 'cnfg', 0xc42d000), ('core', 'core', 0xc400000),
                                ('chnls', 'channels', 0xc500000), ('obsrvr', 'observer', 0xc440000)]:
        require(label in regions and regions[label][0] == spmi[key] == address, f'SPMI {label} differs')
    pmic = bus.child('qcom,pmk8350@0')
    require(pmic and pmic.cells('reg') == [0, 0], 'expected PMK8350 USID 0')
    sdam = pmic.child('sdam@7100')
    require(sdam and 'qcom,spmi-sdam' in sdam.compatible() and sdam.cell('reg') == 0x7100, 'missing SDAM')
    cell = sdam.child('restart@48')
    reason = root.find('/soc/reboot_reason')
    require(cell and cell.cells('reg') == [0x48, 1] and cell.cells('bits') == [1, 7] and
            reason and reason.enabled() and 'qcom,reboot-reason' in reason.compatible() and
            reason.strings('nvmem-cell-names') == ['restart_reason'] and
            reason.cells('nvmem-cells') == [cell.cell('phandle')], 'unexpected bootloader restart cell')


def check_torch(bus, torch):
    pmic = bus.child('qcom,pm8350c@2')
    require(pmic and pmic.enabled() and pmic.cells('reg') == [2, 0], 'expected PM8350C USID 2')
    flash = pmic.child('qcom,flash_led@ee00')
    alarm = pmic.child('qcom,temp-alarm@a00')
    for node, key, compatible in [(flash, 'flash', 'qcom,pm8350c-flash-led'),
                                  (alarm, 'alarm', 'qcom,spmi-temp-alarm')]:
        require(node and node.enabled() and compatible in node.compatible() and
                0x20000 + node.cell('reg') == torch[key] << 8, f'torch {key} peripheral differs')
    # Android switch_2 enables configured LEDs across both symmetric groups.
    # Only the first pair carries current in the measured Quick Settings mode.
    for index, mask in enumerate((torch['channel_mask'], 0x06, 0x0f)):
        switch = flash.child(f'qcom,led_switch_{index}')
        require(switch and switch.cell('qcom,led-mask') == mask and 'qcom,symmetry-en' in switch.props,
                f'torch switch {index} differs')
    for index in (0, 3):
        led = flash.child(f'qcom,torch_{index}')
        require(led and led.cell('qcom,id') == index and led.cell('qcom,ires-ua') == 12500 and
                led.cell('qcom,max-current-ma') * 1000 >= torch['max_ua'], f'torch LED {index} differs')


def check_monitors(root, board, soc):
    bus = root.find('/soc/qcom,spmi@c42d000')
    check_torch(bus, board['torch'])
    pmk = bus.child('qcom,pmk8350@0')
    pon = pmk.child('pon_hlos@1300')
    keys = board['buttons']
    require(pon and pon.cell('reg') == keys['pon'] << 8, 'PON_HLOS address differs')
    for name, bit, code in [('pwrkey', 7, 116), ('resin', 6, 114)]:
        key = pon.child(name)
        require(key and key.cell('linux,code') == code and
                key.cells('interrupts')[:3] == [0, keys['pon'], bit], f'{name} wiring differs')
    gpio = bus.find('qcom,pm8350@1/pinctrl@8800')
    up = root.find('/soc/gpio_keys/vol_up')
    require(gpio and up and up.cell('linux,code') == 115 and
            up.cells('gpios') == [gpio.cell('phandle'), 6, 1] and
            keys['volume_up'] == 0x100 + (gpio.cell('reg') >> 8) + 6 - 1, 'volume up wiring differs')
    rtc = pmk.child('rtc@6100')
    require(rtc and 'qcom,pmk8350-rtc' in rtc.compatible() and rtc.strings('reg-names')[0:1] == ['rtc']
            and rtc.cell('reg') == board['rtc']['peripheral'] << 8, 'RTC_RW address differs')
    for addr in soc['thermal']['tsens']:
        node = root.find(f'/soc/thermal-sensor@{addr:x}')
        require(node and 'qcom,tsens-v2' in node.compatible() and node.cell('reg') == addr
                and node.cell('#qcom,sensors') == 16, f'TSENS at {addr:#x} differs')


def check_dsps(root, board, regs, soc):
    ipcc = root.find('/soc/qcom,ipcc@ed18000')
    require(ipcc and ipcc.cell('phandle'), 'missing IPCC mailbox')
    for dsp, addr, compatible, peer, pid, client, smem in (
            ('adsp', '03000000', 'qcom,cape-adsp-pas', 'adsp', 2, 3, [443, 429]),
            ('slpi', '02400000', 'qcom,waipio-slpi-pas', 'dsps', 3, 4, [481, 430])):
        start, size = board[dsp]['memory'], board[dsp]['memory_size']
        path = f'/reserved-memory/{dsp}_region@{start:x}'
        region = root.find(path)
        remote = root.find(f'/soc/remoteproc-{dsp}@{addr}')
        require(region and 'no-map' in region.props and regs.get(path) == [(start, size)] and
                remote and compatible in remote.compatible() and region.cell('phandle') and
                remote.cells('memory-region') == [region.cell('phandle')], f'{dsp} PAS or reservation differs')
        edge = remote.child('glink-edge')
        smp = root.find('/soc/qcom,smp2p-' + peer)
        for node, signal in ((edge, 0), (smp, 2)):
            require(node and node.cell('qcom,remote-pid') == pid and
                    node.cells('mboxes') == [ipcc.cell('phandle'), client, signal], f'{dsp} IPC differs')
        require(smp.cells('qcom,smem') == smem, f'{dsp} SMP2P items differ')
        channels = {n.string('qcom,glink-channels') for _, n in edge.walk() if 'qcom,glink-channels' in n.props}
        require('IPCRTR' in channels, f'{dsp} lacks IPCRTR')
        if dsp == 'adsp':
            require({'adsp_apps', 'PMIC_RTR_ADSP_APPS'} <= channels and edge.child('qcom,gpr'),
                    'expected ADSP GPR and battery channels')
        else:
            require('fastrpcglink-apps-dsp' in channels, 'SLPI has no FastRPC channel')
    rpc = root.find('/soc/qcom,msm_fastrpc')
    smmu = root.find(f"/soc/apps-smmu@{soc['smmu']['apps']:x}")
    client = rpc.child('qcom,msm_fastrpc_compute_cb13') if rpc else None
    require(rpc and 'qcom,fastrpc-slpi-sensors-pdr' in rpc.props and smmu and client and
            client.string('label') == 'sdsprpc-smd' and
            client.cells('iommus') == [smmu.cell('phandle'), board['slpi']['fastrpc_stream'], 0] and
            client.cells('qcom,iommu-dma-addr-pool') == [board['slpi']['fastrpc_iova'], 0x78000000],
            'expected the first SLPI FastRPC session and its DMA pool')


def check_gen7(root, regs, g):
    # The GMU unit address differs from its first reg on Cape.
    gpu = root.find('/soc/qcom,kgsl-3d0@3d00000')
    gmu = root.find('/soc/qcom,gmu@3d69000')
    cc = root.find('/soc/clock-controller@3d90000')
    smmu = root.find('/soc/kgsl-smmu@3da0000')
    require(gpu and 'qcom,adreno-gpu-gen7-4-0' in gpu.compatible() and
            gpu.cell('qcom,chipid') == g['chip_id'] and gmu and 'qcom,gen7-gmu' in gmu.compatible() and
            cc and 'qcom,cape-gpucc' in cc.compatible() and cc.regs(1, 1)[0] == (g['gpucc'], 0xa000),
            'unexpected Adreno revision or clock controller')
    for node, regions in ((gpu, {0: ('gpu', 0x40000), 2: ('rscc', 0x10000), 4: ('cx_misc', 0x1000)}),
                          (gmu, {0: ('gmu', 0x37000), 1: ('pdc', 0x10000)})):
        windows = node.regs(1, 1)
        for i, (key, size) in regions.items():
            require(i < len(windows) and windows[i] == (g[key], size), f'Gen7 {key} window differs')
    require(smmu and smmu.regs(1, 1)[0] == (g['smmu'], 0x40000) and
            smmu.cells('qcom,actlr') == [0, 0x7ff, g['actlr']] and
            'qcom,use-3-lvl-tables' in smmu.props, 'unexpected GPU SMMU')
    iommu = root.find('/soc/qcom,kgsl-iommu@3da0000')
    require(iommu and smmu.cell('phandle'), 'missing KGSL IOMMU')
    for node, sid in ((gmu, 5), (iommu.child('gfx3d_user'), 0), (iommu.child('gfx3d_lpac'), 1)):
        require(node and node.cells('iommus') == [smmu.cell('phandle'), sid, 0x400],
                f'Gen7 SID {sid} differs')
    path = f"/reserved-memory/gpu_microcode_region@{g['zap_base']:x}"
    zap, region = gpu.child('zap-shader'), root.find(path)
    require(zap and region and 'no-map' in region.props and region.cell('phandle') and
            zap.cells('memory-region') == [region.cell('phandle')] and
            regs.get(path) == [(g['zap_base'], g['zap_size'])], 'unexpected GPU ZAP reservation')
    opp = gpu.find('qcom,gpu-pwrlevels/qcom,gpu-pwrlevel@12')
    bus = gpu.cells('qcom,bus-table-ddr')
    require(opp and opp.cell('qcom,gpu-freq') == g['min_khz'] * 1000 and
            opp.cell('qcom,level') == g['gfx_level'] and opp.cell('qcom,cx-level') == g['cx_level'] and
            opp.cell('qcom,bus-freq') == 2 and len(bus) > 2 and bus[2] == g['bus_kbps'],
            'unexpected GPU test operating point')


def check_fdt(path, board, soc):
    from Library import OcDeviceTreeLib, OcProfileLib

    dtb = path.read_bytes()
    root = OcDeviceTreeLib.parse_dtb(dtb)
    require('qcom,cape' in root.compatible(), 'expected a Cape device tree')
    regs = OcProfileLib.regs_by_path(root)
    chosen = root.find('/chosen')
    require(chosen and any(arg.split(':', 1)[0] == f'msm_drm.dsi_display0={PANEL}'
                           for arg in chosen.string('bootargs').split()), 'unexpected active panel')
    check_payload(dtb, regs, chosen)
    check_dsps(root, board, regs, soc)
    check_gen7(root, regs, soc['gen7'])
    splash = OcProfileLib.splash(root, regs)
    require(splash and splash[0] == board['loader']['fb_base'] and splash[1] >= STRIDE * HEIGHT * 4,
            'the framebuffer does not fit splash_region at the expected address')
    panel = next((node for _, node in root.walk() if node.name == PANEL), None)
    require(panel and any(n.cell('qcom,mdss-dsi-panel-width') == WIDTH and
                          n.cell('qcom,mdss-dsi-panel-height') == HEIGHT for _, n in panel.walk()),
            'expected a 1080x2412 Visionox timing')

    light = board['backlight']
    require(panel.string('qcom,mdss-dsi-panel-type') == 'dsi_cmd_mode' and
            panel.string('qcom,mdss-dsi-bl-pmic-control-type') == 'bl_ctrl_dcs' and
            'qcom,mdss-dsi-bl-inverted-dbv' in panel.props and
            light['min'] == panel.cell('qcom,mdss-dsi-bl-min-level') and
            light['max'] + 1 == panel.cell('qcom,mdss-dsi-bl-hbm-level') <= panel.cell('qcom,mdss-dsi-bl-max-level'),
            'DCS brightness or HBM range differs')

    primary = root.find('/soc/qcom,dsi-display-primary')
    require(primary and primary.cells('qcom,platform-te-gpio')[1:] == [light['te_pin'], 0] and
            primary.cell('qcom,dsi-default-panel') == panel.cell('phandle'), 'unexpected TE pin or primary panel')
    # Rebuild the Qualcomm headers. Only independent LP writes to VC0 without waits or ACK.
    timings = {n.cell('qcom,mdss-dsi-panel-framerate'): n for _, n in panel.walk()
               if n.name.startswith('timing@')}
    # Android has a separate PHY preset for timing@1 even though its lane
    # clock is unchanged. Check both presets explicitly. XNU keeps the
    # working firmware link for command-mode transfers.
    base_phy = bytes.fromhex('00 24 09 09 1a 24 09 09 09 02 04 00 1e 0e')
    phy = {60: base_phy, 90: bytes.fromhex('00 1c 07 07 17 21 07 07 08 02 04 00 18 0c'), 120: base_phy}
    for mode in light['modes']:
        hz = mode['hz']
        t = timings.get(hz)
        require(t and t.cell('qcom,mdss-dsi-panel-clockrate') == 897000000 and
                t.cell('qcom,mdss-dsi-panel-width') == WIDTH and t.cell('qcom,mdss-dsi-panel-height') == HEIGHT,
                f'unexpected DSI link for {hz} Hz')
        current = t.props.get('qcom,mdss-dsi-panel-phy-timings')
        require(current == phy[hz] and t.cells('qcom,dsi-dyn-clk-list') == [897000000],
                f'unexpected PHY or dynamic clock table for {hz} Hz')
        packets = bytearray()
        for cmd in mode['commands']:
            packet = bytes.fromhex(cmd)
            packets.extend([packet[0], 1, 0, 0, 0, 0, len(packet) - 1])
            packets.extend(packet[1:])
        key = 'qcom,mdss-dsi-timing-switch-command'
        require(t.props.get(key) == packets and t.string(key + '-state', 'dsi_lp_mode') == 'dsi_lp_mode',
                f'{hz} Hz timing commands differ from the active panel')

    platform = soc['platform']
    gic = root.find('/soc/interrupt-controller@17100000')
    require(gic and gic.regs(1, 1) == [(platform['gic_dist'], 0x10000),
                                       (platform['gic_redist'], platform['gic_redist_size'])],
            'unexpected GIC regions')
    require(gic.cells('redistributor-stride') == [0, platform['gic_redist_stride']], 'unexpected GICR stride')
    keys = ('cores', 'core_shift', 'small_cores', 'psci')
    require(OcProfileLib.cpus(root) == {k: platform[k] for k in keys}, 'CPU topology or PSCI mismatch')
    freq = soc['cpufreq']
    size = freq['epss_domain_size']
    domains = [(freq['epss'] + i * size, size) for i in range(len(freq['domain_cores']))]
    require(regs.get('/soc/qcom,cpufreq-hw', [])[:len(domains)] == domains, 'EPSS domains differ')
    epss = root.find('/soc/qcom,cpufreq-hw')
    require('qcom,cpufreq-hw-epss' in epss.compatible() and epss.cell('qcom,lut-row-size') == 4,
            'unexpected EPSS registers or row stride')
    groups = [i for i, count in enumerate(freq['domain_cores']) for _ in range(count)]
    for core, group in enumerate(groups):
        cpu = root.find(f"/cpus/cpu@{core << platform['core_shift']:x}")
        require(cpu and cpu.cells('qcom,freq-domain')[:2] == [epss.cell('phandle'), group],
                f'CPU{core} EPSS domain differs')
    require(platform['io_base'] <= soc['clocks']['gcc'] and
            platform['io_base'] + platform['io_size'] >= domains[-1][0] + size,
            'I/O window must cover GCC through the last EPSS domain')
    check_reboot_reason(root, soc['spmi'])
    check_monitors(root, board, soc)
    clocks = soc['clocks']
    # The firmware's DSI0 uses INTF1. The controller and scan counters are separate mappings.
    dsi = root.find('/soc/qcom,mdss_dsi_ctrl0@ae94000')
    require(dsi and dsi.strings('reg-names')[::2] == ['dsi_ctrl', 'mdp_intf_base'] and
            dsi.regs(1, 1)[::2] == [(soc['display']['dsi0'], 0x400), (soc['display']['intf1'], 0x300)],
            'DSI0 or INTF1 differs')
    cc = regs.get('/soc/clock-controller@af00000', [])
    require(cc and cc[0][0] == clocks['dispcc'] and
            all(0 <= v <= cc[0][1] - 4 for k, v in clocks.items() if k.startswith('dispcc_mdss_')),
            'MDSS clock register outside DISPCC')
    gdsc = root.find('/soc/qcom,gdsc@af09000')
    require(gdsc and gdsc.cell('reg') == clocks['dispcc'] + clocks['dispcc_mdss_gdscr'], 'MDSS GDSC differs')
    # SPI power votes use the application processor's RPMh sequencer and the firmware command DB.
    rpmh = soc['rpmh']
    rsc = root.find('/soc/rsc@17a00000')
    require(rsc and rsc.cell('qcom,drv-id') == 2 and rsc.strings('reg-names')[2:3] == ['drv-2'] and
            rsc.regs(1, 1)[2:3] == [(rpmh['rsc'], 0x10000)] and rsc.cell('qcom,tcs-offset') == rpmh['tcs_offset'],
            'RPMh application sequencer differs')
    # Linux dt-bindings/soc/qcom,rpmh-rsc.h numbers sleep/wake before active.
    config = rsc.cells('qcom,tcs-config')
    require(config[::2] == [2, 0, 1, 3, 4] and config[1::2] == rpmh['tcs_counts'],
            'RPMh TCS order or counts differ')
    db = root.find('/reserved-memory/aop_cmd_db_region@80860000')
    require(db and 'qcom,cmd-db' in db.compatible() and
            db.regs(2, 2) == [(rpmh['cmd_db'], rpmh['cmd_db_size'])], 'RPMh command database differs')
    check_haptic(root, board['haptic'])
    check_touch(root, board['touch'])
    print('FDT: panel, framebuffer, GIC, CPU, EPSS, RPMh, SPMI, keys, RTC, TSENS, DISPCC, DCS brightness, 60/90/120 Hz, Awinic, PM8350C torch, Goodix, ADSP, SLPI, FastRPC and Gen7 GPU OK', flush=True)


def build_loader(kernel, *, large_memory=False):
    from Library import OcDuetLib

    # Use a public placeholder even if an identity from a private IPSW is already present.
    loader = kernel / 'arch/arm64/boot'
    # Keep the loader that requires larger bootstrap tables separate from
    # the default USB image and the QEMU smoke-test loader.
    out = OUT / 'large-memory' if large_memory else OUT
    out.mkdir(parents=True, exist_ok=True)
    identity = out / 'placeholder.h'
    identity.write_bytes(subprocess.check_output([sys.executable, loader / 'mkidentity.py', '--placeholder']))
    flags = f'-DPAYLOAD_BASE={PAYLOAD:#x}ULL -DPAYLOAD_MAX_SIZE={OcDuetLib.PAYLOAD_MAX:#x}ULL'
    if large_memory:
        require('LOADER_LARGE_MEMORY' in (loader / 'src/conventions.h').read_text(),
                'update the kernel checkout and rebuild XNU with larger bootstrap tables first')
        flags += ' -DLOADER_LARGE_MEMORY=1'
    env = dict(os.environ, LOADER_OUT=str(out), LOADER_IDENTITY=str(identity), LOADER_CFLAGS=flags)
    subprocess.run([loader / 'build.sh'], cwd=kernel, env=env, check=True)
    return out / 'loader.efi'


def smoke(kernel, board):
    from Library import OcBootImageLib, OcDuetLib

    efi = build_loader(kernel).read_bytes()
    duet = OcDuetLib.build(OUT / 'OpenDuet.bin').read_bytes()
    payload = OcBootImageLib.payload([('loader.efi', efi)])
    fb = board['loader']['fb_base']
    image = OcDuetLib.boot_image(duet, payload, b'', (fb, WIDTH, HEIGHT, STRIDE),
                                 header_version=board['uefi']['header_version'], payload_base=PAYLOAD)
    require(OcBootImageLib.header_version(image) == 4, 'expected a v4 Android boot header')
    size, = struct.unpack_from('<I', image, 8)
    # QEMU replaces ABL here. Only the decompressed arm64 image is passed to the emulator.
    with tempfile.TemporaryDirectory() as work:
        raw = Path(work) / 'kernel'
        raw.write_bytes(gzip.decompress(image[4096:4096 + size]))
        log = subprocess.check_output([
            'qemu-system-aarch64', '-machine', 'virt,gic-version=3,virtualization=on', '-cpu', 'cortex-a76',
            '-m', '2560M', '-accel', 'tcg', '-kernel', raw, '-display', 'none', '-serial', 'stdio',
            '-monitor', 'none', '-no-reboot', '-nic', 'none'], timeout=30).replace(b'\r', b'')
    (OUT / 'qemu.log').write_bytes(log)
    # "no kernel" alone can also mean a malformed payload. Check the parsed entry first.
    lines = iter(log.splitlines())
    for line in (f'display {WIDTH} x {HEIGHT} at {fb:x}', 'platform pong',
                 f"payload entry 'loader.efi' size {len(efi):x}", 'no kernel in payload'):
        require(line.encode() in lines, f'missing or out of order: "{line}" in {OUT / "qemu.log"}')
        print(f'QEMU: {line}')


def check_xnu(kernel, board, xnu):
    """Run our loader and phone_first arguments on virt's hardware, with the HakiOS test shell."""
    import image
    from Library import OcBootImageLib, OcDuetLib

    binary = xnu.read_bytes()
    require(b'\0pong\0' in binary, 'rebuild XNU with HAKIOS_DEVICES pointing to this repository')
    cmdline = image.boot_arguments(board, 'phone_first') + ' rd=md0'
    log = OUT / 'qemu-xnu.log'
    with tempfile.TemporaryDirectory() as work:
        root = Path(work) / 'root.img'
        payload = Path(work) / 'virt.payload'
        subprocess.run([kernel / 'tools/qemu-root.sh', root], check=True)
        entries = [('loader.efi', (OUT / 'loader.efi').read_bytes()), ('kernel', binary), ('ramdisk', root.read_bytes())]
        data = OcBootImageLib.payload(entries, cmdline)
        require(len(data) <= OcDuetLib.PAYLOAD_MAX, 'the test XNUP is too large')
        payload.write_bytes(data)
        subprocess.run([kernel / 'tools/qemu-kernel.sh', '--image', payload, '--cpus', '1', '--no-devices',
                        '--until', r'a shell on the console|panic\(', '--seconds', '60', '--log', log,
                        '--type', 'sysctl hw.ncpu hw.activecpu hw.board.name kern.ostype\n'],
                       env=dict(os.environ, QEMU_PAYLOAD_BASE=hex(PAYLOAD)), check=True)
    output = log.read_bytes().replace(b'\r', b'')
    require(b'panic(' not in output and b'a shell on the console' in output, f'XNU boot failed, see {log}')
    for line in (b'hw.ncpu: 1', b'hw.activecpu: 1', b'hw.board.name: qemu-virt', b'kern.ostype: Darwin'):
        require(line in output.splitlines(), f'missing {line!r} in {log}')
    print('XNU: qemu-virt, phone_first, 1 active CPU, Darwin test shell OK')


def check_static_init(data, path):
    """libmini _start expects the stack from XNU, not a call from dyld."""
    require(len(data) >= 32, f'{path}: short Mach-O header')
    magic, cpu, _, kind, count, size, flags, _ = struct.unpack_from('<8I', data)
    require((magic, cpu, kind) == (0xfeedfacf, 0x0100000c, 2), f'{path}: expected an arm64 executable')
    at, end = 32, 32 + size
    require(end <= len(data), f'{path}: truncated Mach-O')
    commands = []
    for _ in range(count):
        require(at + 8 <= end, f'{path}: short load command')
        command, length = struct.unpack_from('<II', data, at)
        require(8 <= length <= end - at, f'{path}: invalid load command size')
        if command == 5:  # LC_UNIXTHREAD, arm_thread_state64
            require(length >= 16 + 68 * 4 and struct.unpack_from('<II', data, at + 8) == (6, 68),
                    f'{path}: invalid arm64 thread state')
        commands.append(command)
        at += length
    # LC_UNIXTHREAD, without MH_DYLDLINK, LC_LOAD_DYLINKER or LC_MAIN.
    require(at == end and commands.count(5) == 1 and not flags & 4 and
            0xe not in commands and 0x80000028 not in commands,
            f'{path}: expected static libmini entry, rebuild both images with the fixed linker')


def check_darwin(kernel, system, root, tree):
    """Check the packaged files before spending minutes on a USB transfer."""
    sys.path[:0] = [str(kernel / 'tools/apfs'), str(kernel / 'arch/arm64/boot')]
    import apfs
    import mkidentity

    for path in (system, root, tree):
        require(path.is_file(), f'missing {path}')
    require(system.stat().st_size <= 0xffffffff, 'System exceeds the fastboot download limit')
    try:
        for image, name, path in [(system, 'System', '/sbin/launchd'), (root, 'hakios', '/sbin/init')]:
            with closing(apfs.Container(str(image))) as container:
                volume = apfs.pick_volume(container, name)
                entry = volume.lookup(path)
                require(entry, f'{name}: missing {path}')
                inode = volume.inode(entry[0])
                require(inode.mode & 0o111, f'{name}: {path} is not executable')
                check_static_init(inode.contents(), f'{name}{path}')
                if name == 'System':
                    for target in ('/sbin/launchd.darwin', '/System/Library/xpc/launchd.plist'):
                        require(volume.lookup(target), f'System: missing {target}')
    except apfs.ApfsError as e:
        raise SystemExit(f'pong: {image}: {e}') from e
    try:
        platform, screen, sections = mkidentity.identity(tree.read_bytes())
        props = dict(sections[0][1])
        target = props['compatible'].split(b'\0')[0].decode('ascii')
        model = props['model'].split(b'\0')[0].decode('ascii')
    except (IndexError, KeyError, ValueError, struct.error) as e:
        raise SystemExit(f'pong: expected the IPSW DeviceTree (.bin or .im4p) at {tree}') from e
    require(target and model, 'empty hw.target or hw.product in the IPSW DeviceTree')
    print('Darwin: static stage0 and init, launchd and job cache present, '
          f'{target} {model} {platform} {screen[0]}x{screen[1]}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernel', type=Path, default=HERE.parent / 'hakios-xnu-kernel')
    parser.add_argument('--dtb', type=Path, help='private /sys/firmware/fdt dump from Pong')
    parser.add_argument('--android-kernel', type=Path, help='Nothing kernel_sm8475 source directory')
    parser.add_argument('--qemu', action='store_true', help='build and run a loader-only smoke test')
    parser.add_argument('--xnu', type=Path, help='also boot this XNU kernel on qemu-virt with phone_first')
    parser.add_argument('--darwin', nargs=3, type=Path, metavar=('SYSTEM', 'ROOT', 'DEVICETREE'),
                        help='check the two Darwin APFS images and IPSW device tree without using the phone')
    args = parser.parse_args()
    kernel = args.kernel.resolve()
    require((kernel / 'tools/boards.py').is_file(), 'pass the kernel checkout with --kernel')
    os.environ['HAKIOS_DEVICES'] = str(HERE)
    sys.path[:0] = [str(kernel / 'tools'), str(kernel / 'boot/opencore')]
    import boards
    import defconfig

    profile = defconfig.arguments(str(HERE / 'configs/pong_8_defconfig'))
    expected = ('cpus=8 cpufreq=1 cpu_gov=1 park_small=1 cpu_spill=1 thermal=1 rtc=1 '
                'buttons=1 touchscreen=1 ddr=0 ufs_native=0 ufs_write=0 gpu=0 metal=0 wifi=0')
    for argument in expected.split():
        require(profile.get(defconfig.key(argument)) == argument, f'pong_8 needs {argument}')
    require('bootcpu' not in profile and 'cpumask' not in profile, 'pong_8 needs all CPUs including CPU0')

    darwin = defconfig.arguments(str(HERE / 'configs/pong_darwin_defconfig'))
    expected_darwin = ('cpus=7 bootcpu=1 vm_compression_limit=131072 systrace=0 launchd_unsecure_cache=1 '
                       'cpufreq=1 cpu_gov=0 thermal=2 th_trip=480 th_clear=440 th_critical=600 th_period_ms=250 '
                       'touchscreen=1 buttons=1 ufs_native=0 ufs_write=0 gpu=0 metal=0 '
                       'caenv=CA_DISABLE_ASYNCHRONOUS=1')
    for argument in expected_darwin.split():
        require(darwin.get(defconfig.key(argument)) == argument, f'pong_darwin needs {argument}')

    auto = defconfig.arguments(str(HERE / 'configs/pong_auto_defconfig'))
    expected_auto = ('cpus=1 bootcpu=1 adsp=1 slpi=1 sensors=1 fb_scan=1 backlight=2 '
                     'bl_level=480 bl_auto=1 bl_auto_offset=150')
    for argument in expected_auto.split():
        require(auto.get(defconfig.key(argument)) == argument, f'pong_auto needs {argument}')
    require('auto_live' not in auto, 'keep the brightness test optional')

    found = next((p for p in boards.board_files() if p.parent.name == 'pong'), None)
    require(found and found.resolve() == HERE / 'pong/board.dts', 'a local copy shadows this package')
    socs, devices = boards.load()
    board = devices['pong']
    require(board['soc'] == 'sm8475', 'expected SM8475')
    gen7 = socs['pong'].get('gen7', {})
    require(gen7.get('chip_id') == 0x07030002 and gen7.get('min_khz') == 220000 and
            gen7.get('zap_base') == 0x8b91a000 and gen7.get('zap_size') == 0x2000 and
            'gpu-a660' not in board['features'] and
            not any(arg.startswith('adreno7=') for arg in board['boot']['bootargs']) and
            'adreno7' not in darwin, 'expected opt-in A730v3 test and private ZAP reservation')
    require({'cpufreq-epss', 'ddr-rpmh', 'display-scan'} <= set(board['features']), 'expected EPSS, DDR and display scan')
    require('touch-goodix' in board['features'] and board['touch'].get('io_shared') and
            board['touch'].get('analog_millivolts') == 2700, 'expected fixed Goodix and shared display rail')
    loader = board.get('loader', {})
    require({'adsp', 'slpi'} <= set(board['features']) and board['adsp'].get('gpr') and
            board['adsp'].get('positive_charging') and board['adsp'].get('batt_temp_property') == 12 and
            board['adsp']['firmware'] == 'fw', 'expected GPR, battery properties and separate SLPI')
    for dsp, base, size in (('adsp', 0x85700000, 0x02800000), ('slpi', 0x88000000, 0x01900000)):
        require((board[dsp]['memory'], board[dsp]['memory_size']) == (base, size), f'{dsp} memory differs')
    require(board['slpi'].get('als_start_delay_ms') == 10000, 'expected a guarded first ALS subscription')
    require(board['slpi'].get('stream_mask') == 0x3f, 'expected accelerometer, gyro, magnetometer, light, proximity and steps')
    require(board['slpi'].get('fastrpc_stream') == 0x541 and board['slpi'].get('fastrpc_iova') == 0x80000000,
            'expected SLPI FastRPC on the first sdsprpc-smd stream')
    require('battery-uefi' in board['features'] and loader.get('uefi_charger') and
            loader.get('uefi_charger_pmic_fg'), 'expected ChargerEx without This and the PmicFg gauge')
    torch = board.get('torch', {})
    require('torch-pm8350c' in board['features'] and torch.get('channel_mask') == 0x09 and
            torch.get('max_ua') == 75000, 'expected Android torch channels 0 and 3 at 75 mA each')
    motor = board.get('haptic', {})
    require('haptic-aw86927' in board['features'] and motor.get('firmware') == 'haptic_ram.bin' and
            motor.get('loop_waveform') == 4 and motor.get('keep_f0'),
            'expected an AW86927 bank with three taps, a loop and a per-unit trim')
    light = board.get('backlight', {})
    require(light.get('type') == 'dcs' and light['panel_mode'] == 'command' and light['bytes'] == 2 and
            light['byte_order'] == 'msb-first' and light['min'] <= light['restore'] <= light['max'] < 4080,
            'expected a two-byte DCS brightness range below HBM')
    require({m['hz']: m.get('interval') for m in light.get('modes', [])} == {60: 2, 90: 1, 120: 1} and
            light.get('te_pin') == 86, 'expected fixed 60, 90 and 120 Hz modes with TE feedback')
    print('External package pong (sm8475) OK', flush=True)
    if args.darwin:
        check_darwin(kernel, *args.darwin)
    if args.dtb:
        check_fdt(args.dtb, board, socs['pong'])
    if args.android_kernel:
        check_clocks(args.android_kernel, socs['pong']['clocks'], board['touch'])
    if args.qemu or args.xnu:
        OUT.mkdir(exist_ok=True)
        smoke(kernel, board)
    if args.xnu:
        check_xnu(kernel, board, args.xnu)


if __name__ == '__main__':
    main()
