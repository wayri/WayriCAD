def summary(r):
    if "link" in r:
        from .coupler import describe
        return describe(r["link"])
    lines = ["QUICK PI    ·    DC resistance at winding RMS current"]
    if "transfer" in r:
        t=r["transfer"]
        lines.insert(0,f'Meshed transitions · {t["local_W"]*1000:.2f} mW · barrel max {t["peak_barrel_J"]:.2f} A/mm² · sheet P99 {t["p99_J"]:.2f} A/mm²')
        if t.get("target_A_mm2") and max(t["peak_barrel_J"],t.get("harmonic_J",0),t["p99_J"])>t["target_A_mm2"]:
            lines.insert(0,"Above the selected density target · review cooling and plating")
        if "harmonic_W" in t:
            lines.insert(0,f'Harmonic contacts · {t["harmonic_W"]*1000:.2f} mW · barrel max {t["harmonic_J"]:.2f} A/mm² · peak deviation {100*t["harmonic_imbalance"]:.2f}%')
        for c in t["banks"]:
            lines.append(c["id"]+" · site A   "+" / ".join(f"{a:.3f}" for a in c.get("hf",{}).get("site_rms_A",c["site_A"])))
    for name, w in r["windings"].items():
        currents = " / ".join(f"{v:.3g}" for v in w["path_A"])
        lines.append(f'{name}    {w["turns"]} turns    {w["ohm"]*1000:.3f} mΩ    {w["watts"]:.4g} W    {currents} A')
        for k, label in (("swing_mT","Pulse ΔB (mT)"), ("force_N","Radial field force (N)"),
                         ("L_uH","AL inductance (µH)"), ("shorted_secondary_uH","Assumed k leakage (µH)")):
            if k in w:
                lines.append(f"    {label}    {w[k]:.5g}")
        for c in w["contacts"]:
            if c.get("via_count",1)>1 and "transfer" not in r:
                lines.append(f'    {c["via_count"]} parallel barrels · ideal sharing {abs(c["barrel_A"][0]):.3g} A each')
            if "transfer" in r:
                continue
            lines.append(f'    {c["kind"]} {c["id"]}    {c["A"]:.4g} A    {1000*c["W"]:.3g} mW    {c["J_A_mm2"]:.4g} A/mm²')
    if "pulse" in r:
        from .pulse import describe
        return "\n".join(describe(r["pulse"])+lines)
    if "coupled" in r:
        c=r["coupled"]
        lines[:0]=["COUPLED FOILS    ·    transformer screen",
            f'Copper {c["copper_W"]:.3f} W    efficiency {c["transformer_efficiency"]:.2%}    leakage {c["leak_nH"]:.2f} nH    equivalent k {c["equivalent_k"]:.6f}',
            "Branch RMS (A)    "+" / ".join(f"{x:.3f}" for x in c["rms_A"]),
            f'Harmonic refinement {c["harmonic_change"]:.3%}    1D window estimate',""]
    if "corner_error" in r:
        lines.insert(0,"Corners unavailable · "+r["corner_error"])
    if "envelope" in r:
        e=r["envelope"]
        w=e["worst"]
        lines[:0]=[f'{len(e["corners"])} CORNERS    ·    '+(", ".join(e["blockers"]) or "within screening targets"),
            f'Worst loss {w["loss_W"]:.3f} W    minimum efficiency {w["efficiency"]:.2%}    max leakage {w["leakage_nH"]:.2f} nH',
            f'Peak ΔB {w["flux_mT"]:.1f} mT    reset reserve {w["reset_reserve"]:.1%}    max RMS factor {w["branch_factor"]:.3f}',
            f'Window left {w["window_remaining_mm"]:.3f} mm    overlap {w["overlap_pF"]:.1f} pF',e["scope"],""]
    ac=r["ac"]
    label="FIXED CURRENT SHARING COMPARISON" if "coupled" in r else "AC COPPER"
    lines += ["", f'{label}    ·    {ac["drive"]}    {ac["harmonics"]} harmonics',
              f'DC basis {ac["dc_RMS_W"]:.4g} W    skin +{ac["skin_extra_W"]:.4g} W    total modelled {ac["copper_W"]:.4g} W',
              "Proximity unresolved" if ac["proximity_W"] is None else f'Foil proximity +{ac["proximity_W"]:.4g} W']
    if "harmonic_change" in ac:
        lines.append(f'Half-grid {ac["half_grid_W"]:.5g} W    refinement change {ac["harmonic_change"]:.3%}')
    if r["core_options"]:
        lines += ["", "3C95    ·    100 °C material sensitivity"]
        for opt in r["core_options"]:
            lines.append(opt["name"]+"    "+(", ".join(opt["blockers"]) or "candidate"))
        m=r["ferrite"]
        if not m:
            lines.append("No compatible catalogue core")
        elif not m["within_screen"]:
            lines.append("Outside nonlinear model range")
        else:
            lines.append("Selected    "+m["assembly"])
            lines.append(f'Peak {m["peak_mT"]:.4g} mT    incremental {m["incremental_uH"]:.4g} µH    exciting {m["exciting_peak_A"]:.3g} A')
            lines.append(f'Core loss {m["core_W"]:.4g} W with assumed exponents    reset {m["assumed_reset_V"]:.4g} V')
    lines += ["", "DIELECTRIC    ·    adjacent projected overlap only"]
    for c in r["interfaces"]:
        ratio = c["strength_ratio"]
        limit = "strength unknown" if ratio is None else f"strength / field {ratio:.3g}×"
        lines.append(f'{c["layers"]}  {c["material"]}    {c["pF"]:.4g} pF    {c["field_V_mm"]:.4g} V/mm    {limit}    {c["edge_mA"]:.3g} mA')
    if not r["interfaces"]:
        lines.append("No coaxial facing pair between separate windings")
    if r["air_reference"]:
        lines += ["","AIR CORE    ·    axisymmetric FEM / mesh change"]
        for key,v in r["air_reference"]["fine"].items():
            lines.append(f'{key}    {v:.5g}    {r["air_reference"]["relative_change"][key]:.2%}')
    si = r["si_straight_reference"]
    lines += ["", "QUICK SI    ·    straight matched neighbour only",
              f'Peak NEXT    {si["next_V"]:.5g} V' if si else "Set si_reference_mm to model a hypothetical reference plane.",
              "", "Sensitivity study only. No isolation rating or EMI compliance.",
              "Routed terminal banks. Verify the exported net graph." if r["routed"] else "Check all external links."]
    return "\n".join(lines)
