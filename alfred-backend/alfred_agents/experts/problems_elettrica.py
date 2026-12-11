"""Problemi di elettrotecnica ed elettronica con risposta verificabile (stesso formato di problems.py).

La risposta la calcola elec.py; le frasi riservate (l'ultima di ogni lingua) restano al banco di prova."""
from __future__ import annotations

import math

from . import elec
from .problems import _pick, fmt, generate as _generate


def led(rng, lang, heldout):
    vs = rng.choice([3.3, 5, 9, 12, 24])
    vf = rng.choice([1.8, 2.0, 2.1, 2.9, 3.1])
    if vf >= vs - 0.5:
        vs = 5
    i = rng.choice([5, 8, 10, 15, 20])
    r = elec.led_resistor(vs, vf, i)
    T = {"it": [f"Un LED con tensione diretta {fmt(vf, lang)} V va alimentato a {fmt(vs, lang)} V con {i} mA. Che "
                f"resistenza serve in serie (valore calcolato, non arrotondato)?",
                f"Devo accendere un LED (Vf = {fmt(vf, lang)} V) da una tensione di {fmt(vs, lang)} V facendo "
                f"passare {i} mA: quanti ohm di resistenza?",
                f"Calcola la resistenza di limitazione per un LED da {fmt(vf, lang)} V e {i} mA su "
                f"un'alimentazione di {fmt(vs, lang)} V."],
         "en": [f"An LED with a forward voltage of {fmt(vf, lang)} V runs from {fmt(vs, lang)} V at {i} mA. What "
                f"series resistance is needed (exact, not rounded)?",
                f"Find the current-limiting resistor for a {fmt(vf, lang)} V, {i} mA LED on a {fmt(vs, lang)} V "
                f"supply."]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"R = (Vs − Vf) / I = ({fmt(vs, 'it')} − {fmt(vf, 'it')}) / {i} mA = {fmt(r['R_calcolata_ohm'], 'it')} Ω.",
             f"Valore standard E24 superiore: {fmt(r['R_standard_ohm'], 'it')} Ω, potenza "
             f"{fmt(r['P_resistenza_W'] * 1000, 'it')} mW."]
    tools = [("elec_formula", {"name": "led_resistor", "params": {"v_supply": vs, "v_led": vf, "i_led_mA": i}})]
    return tpl, r["R_calcolata_ohm"], "ohm", "Ω", steps, tools, ho


def divider(rng, lang, heldout):
    vin = rng.choice([5, 9, 12, 15, 24])
    r1 = rng.choice([1, 2.2, 3.3, 4.7, 10, 22, 47]) * 1000
    r2 = rng.choice([1, 2.2, 3.3, 4.7, 10, 22, 47]) * 1000
    vo = vin * r2 / (r1 + r2)
    T = {"it": [f"Partitore resistivo: R1 = {fmt(r1 / 1000, lang)} kΩ verso Vin = {vin} V, R2 = "
                f"{fmt(r2 / 1000, lang)} kΩ verso massa. Quanto vale la tensione d'uscita a vuoto?",
                f"Con {vin} V in ingresso, una resistenza da {fmt(r1 / 1000, lang)} kΩ in alto e una da "
                f"{fmt(r2 / 1000, lang)} kΩ in basso: che tensione c'è sul punto centrale?",
                f"Calcola Vout di un partitore {fmt(r1 / 1000, lang)} kΩ / {fmt(r2 / 1000, lang)} kΩ alimentato a "
                f"{vin} V (R2 lato massa)."],
         "en": [f"A voltage divider has R1 = {fmt(r1 / 1000, lang)} kΩ to Vin = {vin} V and R2 = "
                f"{fmt(r2 / 1000, lang)} kΩ to ground. What is the unloaded output voltage?",
                f"Compute Vout of a {fmt(r1 / 1000, lang)} kΩ / {fmt(r2 / 1000, lang)} kΩ divider fed with {vin} V "
                f"(R2 to ground)."]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"Vout = Vin · R2 / (R1 + R2) = {vin} · {fmt(r2, 'it')} / {fmt(r1 + r2, 'it')} = {fmt(vo, 'it')} V."]
    tools = [("circuit_solve", {"netlist": f"V1 in 0 DC {vin}\nR1 in out {r1:g}\nR2 out 0 {r2:g}"})]
    return tpl, vo, "V", "V", steps, tools, ho


def rc_filter(rng, lang, heldout):
    r = rng.choice([1, 1.5, 2.2, 4.7, 10, 22]) * 1000
    c = rng.choice([1, 2.2, 4.7, 10, 22, 47, 100]) * 1e-9
    fc = 1 / (2 * math.pi * r * c)
    inverse = rng.random() < 0.4
    if inverse:
        fc_req = round(fc, -1) if fc > 100 else round(fc, 1)
        c_ans = 1 / (2 * math.pi * r * fc_req)
        T = {"it": [f"Che capacità serve per un filtro passa basso RC con R = {fmt(r / 1000, lang)} kΩ e frequenza "
                    f"di taglio {fmt(fc_req, lang)} Hz?",
                    f"Voglio un taglio a {fmt(fc_req, lang)} Hz con una resistenza da {fmt(r / 1000, lang)} kΩ: "
                    f"quanti nF di condensatore?",
                    f"Dimensiona C (in nF) per un RC del primo ordine a {fmt(fc_req, lang)} Hz con "
                    f"{fmt(r / 1000, lang)} kΩ."],
             "en": [f"What capacitance gives an RC low-pass cutoff of {fmt(fc_req, lang)} Hz with R = "
                    f"{fmt(r / 1000, lang)} kΩ?",
                    f"Size C (in nF) for a first-order RC at {fmt(fc_req, lang)} Hz with {fmt(r / 1000, lang)} kΩ."]}
        tpl, ho = _pick(rng, T, lang, heldout)
        steps = [f"C = 1 / (2π·R·fc) = 1 / (2π·{fmt(r, 'it')}·{fmt(fc_req, 'it')}) = {fmt(c_ans * 1e9, 'it')} nF."]
        tools = [("calc", {"code": f"1 / (2 * pi * {r:g} * {fc_req:g}) * 1e9"})]
        return tpl, c_ans * 1e9, "nF", "nF", steps, tools, ho
    T = {"it": [f"Filtro RC passa basso con R = {fmt(r / 1000, lang)} kΩ e C = {fmt(c * 1e9, lang)} nF: qual è la "
                f"frequenza di taglio a −3 dB?",
                f"Calcola la frequenza di taglio di un RC da {fmt(r / 1000, lang)} kΩ e {fmt(c * 1e9, lang)} nF.",
                f"A che frequenza un passa basso {fmt(r / 1000, lang)} kΩ / {fmt(c * 1e9, lang)} nF attenua di 3 dB?"],
         "en": [f"An RC low-pass filter has R = {fmt(r / 1000, lang)} kΩ and C = {fmt(c * 1e9, lang)} nF. What is "
                f"the −3 dB cutoff frequency?",
                f"At what frequency does a {fmt(r / 1000, lang)} kΩ / {fmt(c * 1e9, lang)} nF low-pass drop by 3 dB?"]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"fc = 1 / (2π·R·C) = 1 / (2π·{fmt(r, 'it')}·{fmt(c, 'it')}) = {fmt(fc, 'it')} Hz."]
    tools = [("elec_formula", {"name": "rc_cutoff", "params": {"r_ohm": r, "c_F": c}})]
    return tpl, fc, "Hz", "Hz", steps, tools, ho


def battery(rng, lang, heldout):
    cap = rng.choice([150, 220, 300, 500, 1000, 2000])
    i_sleep = rng.choice([0.005, 0.01, 0.02, 0.05])
    i_act = rng.choice([5, 12, 30, 80])
    t_act = rng.choice([0.5, 1, 2, 5])
    period = rng.choice([30, 60, 300, 600])
    avg = (i_act * t_act + i_sleep * (period - t_act)) / period
    hours = cap / avg
    T = {"it": [f"Un sensore a batteria ({cap} mAh) dorme assorbendo {fmt(i_sleep * 1000, lang)} µA e ogni {period} s "
                f"si sveglia per {fmt(t_act, lang)} s assorbendo {i_act} mA. Considerando tutta la capacità, quante "
                f"ore dura?",
                f"Batteria da {cap} mAh; ciclo di {period} s con {fmt(t_act, lang)} s a {i_act} mA e il resto a "
                f"{fmt(i_sleep * 1000, lang)} µA. Autonomia in ore (capacità piena, nessuna perdita)?",
                f"Quante ore di autonomia ha un dispositivo da {i_act} mA attivo per {fmt(t_act, lang)} s ogni "
                f"{period} s e {fmt(i_sleep * 1000, lang)} µA a riposo, con {cap} mAh (tutti utilizzabili)?"],
         "en": [f"A {cap} mAh battery powers a sensor that sleeps at {fmt(i_sleep * 1000, lang)} µA and every "
                f"{period} s wakes for {fmt(t_act, lang)} s at {i_act} mA. Using the full capacity, how many hours "
                f"does it last?",
                f"Battery life in hours: {cap} mAh, {i_act} mA for {fmt(t_act, lang)} s every {period} s, "
                f"{fmt(i_sleep * 1000, lang)} µA otherwise (full capacity, no losses)?"]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"Corrente media = ({i_act}·{fmt(t_act, 'it')} + {fmt(i_sleep, 'it')}·{fmt(period - t_act, 'it')}) / "
             f"{period} = {fmt(avg, 'it', 4)} mA.",
             f"Autonomia = {cap} / {fmt(avg, 'it', 4)} = {fmt(hours, 'it')} h."]
    tools = [("elec_formula", {"name": "duty_average", "params": {"currents_mA": [i_act, i_sleep],
                                                                  "durations_s": [t_act, period - t_act]}}),
             ("elec_formula", {"name": "battery_life", "params": {"capacity_mAh": cap, "avg_current_mA": avg,
                                                                  "efficiency": 1, "usable_fraction": 1}})]
    return tpl, hours, "hour", "h", steps, tools, ho


def cable(rng, lang, heldout):
    L = rng.choice([10, 15, 20, 25, 30, 40, 50])
    i = rng.choice([6, 10, 13, 16, 20, 25])
    s = rng.choice([1.5, 2.5, 4, 6])
    d = elec.cable_drop(L, i, s)
    T = {"it": [f"Linea monofase a 230 V in rame, lunga {L} m, sezione {fmt(s, lang)} mm², con {i} A (cosφ = 1). "
                f"Qual è la caduta di tensione percentuale?",
                f"Quanto cala la tensione, in percentuale, su {L} m di cavo in rame da {fmt(s, lang)} mm² che porta "
                f"{i} A a 230 V monofase (carico resistivo)?",
                f"Caduta di tensione % per {i} A su un cavo di rame da {fmt(s, lang)} mm² lungo {L} m (230 V, "
                f"monofase, cosφ 1)?"],
         "en": [f"A 230 V single-phase copper line, {L} m long, {fmt(s, lang)} mm², carries {i} A (pf = 1). What is "
                f"the percentage voltage drop?",
                f"Percent voltage drop for {i} A over {L} m of {fmt(s, lang)} mm² copper cable at 230 V single "
                f"phase, resistive load?"]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"ΔV = 2·ρ·L·I/S = 2·0,0175·{L}·{i}/{fmt(s, 'it')} = {fmt(d['caduta_V'], 'it')} V.",
             f"ΔV% = {fmt(d['caduta_V'], 'it')}/230·100 = {fmt(d['caduta_percento'], 'it')} %."]
    tools = [("elec_formula", {"name": "cable_drop", "params": {"length_m": L, "current_A": i, "section_mm2": s}})]
    return tpl, d["caduta_percento"], "", "%", steps, tools, ho


def three_phase(rng, lang, heldout):
    i = rng.choice([5, 8, 10, 16, 25, 32])
    pf = rng.choice([0.8, 0.85, 0.9, 0.95])
    P = math.sqrt(3) * 400 * i * pf / 1000
    T = {"it": [f"Un motore trifase a 400 V assorbe {i} A con cosφ {fmt(pf, lang)}. Quanta potenza attiva assorbe in "
                f"kW?",
                f"Potenza attiva (kW) di un carico trifase: 400 V concatenati, {i} A di linea, fattore di potenza "
                f"{fmt(pf, lang)}.",
                f"Che potenza attiva prende dalla rete una macchina trifase 400 V con {i} A e cosφ = {fmt(pf, lang)}?"],
         "en": [f"A 400 V three-phase motor draws {i} A at a power factor of {fmt(pf, lang)}. What is its active "
                f"power in kW?",
                f"Active power (kW) of a three-phase load: 400 V line-to-line, {i} A, pf {fmt(pf, lang)}."]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"P = √3·V·I·cosφ = 1,732·400·{i}·{fmt(pf, 'it')} = {fmt(P, 'it')} kW."]
    tools = [("elec_formula", {"name": "power_ac", "params": {"voltage": 400, "current_A": i, "cos_phi": pf,
                                                              "system": "trifase"}})]
    return tpl, P, "kW", "kW", steps, tools, ho


def regulator(rng, lang, heldout):
    vin = rng.choice([5, 7.5, 9, 12])
    vout = rng.choice([3.3, 5]) if vin > 5.5 else 3.3
    i = rng.choice([0.1, 0.2, 0.3, 0.5])
    rth = rng.choice([50, 65, 90, 120])
    tj = 25 + (vin - vout) * i * rth
    T = {"it": [f"Un regolatore lineare porta {fmt(vin, lang)} V a {fmt(vout, lang)} V con {fmt(i * 1000, lang)} mA. "
                f"Con Rth giunzione-ambiente di {rth} °C/W e 25 °C d'ambiente, che temperatura raggiunge la giunzione?",
                f"Temperatura di giunzione di un LDO da {fmt(vin, lang)} a {fmt(vout, lang)} V, carico "
                f"{fmt(i * 1000, lang)} mA, Rθja = {rth} °C/W, ambiente 25 °C?",
                f"Quanto scalda (temperatura di giunzione) un regolatore lineare {fmt(vin, lang)} → {fmt(vout, lang)} V "
                f"che eroga {fmt(i * 1000, lang)} mA, con {rth} °C/W verso un ambiente a 25 °C?"],
         "en": [f"A linear regulator drops {fmt(vin, lang)} V to {fmt(vout, lang)} V at {fmt(i * 1000, lang)} mA. "
                f"With a junction-to-ambient resistance of {rth} °C/W and 25 °C ambient, what is the junction "
                f"temperature?",
                f"Junction temperature of a {fmt(vin, lang)} → {fmt(vout, lang)} V LDO at {fmt(i * 1000, lang)} mA, "
                f"θja = {rth} °C/W, 25 °C ambient?"]}
    tpl, ho = _pick(rng, T, lang, heldout)
    p = (vin - vout) * i
    steps = [f"P = (Vin − Vout)·I = {fmt(vin - vout, 'it')}·{fmt(i, 'it')} = {fmt(p, 'it')} W.",
             f"Tj = Ta + P·Rth = 25 + {fmt(p, 'it')}·{rth} = {fmt(tj, 'it')} °C."]
    tools = [("elec_formula", {"name": "linear_regulator", "params": {"v_in": vin, "v_out": vout, "i_out_A": i,
                                                                      "rth_ja": rth}})]
    return tpl, tj, "degC", "°C", steps, tools, ho


def lc_res(rng, lang, heldout):
    L = rng.choice([1, 2.2, 4.7, 10, 22, 47, 100]) * 1e-6
    C = rng.choice([10, 22, 47, 100, 220, 470, 1000]) * 1e-12
    f = 1 / (2 * math.pi * math.sqrt(L * C))
    T = {"it": [f"Un circuito risonante ha L = {fmt(L * 1e6, lang)} µH e C = {fmt(C * 1e12, lang)} pF. A che frequenza "
                f"risuona, in MHz?",
                f"Frequenza di risonanza (MHz) di un LC con {fmt(L * 1e6, lang)} µH e {fmt(C * 1e12, lang)} pF?",
                f"Calcola in MHz la risonanza di un induttore da {fmt(L * 1e6, lang)} µH con un condensatore da "
                f"{fmt(C * 1e12, lang)} pF."],
         "en": [f"An LC tank has L = {fmt(L * 1e6, lang)} µH and C = {fmt(C * 1e12, lang)} pF. What is its resonant "
                f"frequency in MHz?",
                f"Resonant frequency (MHz) of {fmt(L * 1e6, lang)} µH with {fmt(C * 1e12, lang)} pF?"]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"f = 1 / (2π·√(L·C)) = 1 / (2π·√({fmt(L, 'it')}·{fmt(C, 'it')})) = {fmt(f / 1e6, 'it')} MHz."]
    tools = [("elec_formula", {"name": "lc_resonance", "params": {"l_H": L, "c_F": C}})]
    return tpl, f / 1e6, "MHz", "MHz", steps, tools, ho


def buck_l(rng, lang, heldout):
    vin = rng.choice([12, 24, 9])
    vout = rng.choice([3.3, 5]) if vin != 9 else 3.3
    i = rng.choice([0.5, 1, 2, 3])
    fsw = rng.choice([300, 500, 1000, 2000]) * 1000
    b = elec.buck(vin, vout, i, fsw, 0.3)
    T = {"it": [f"Buck da {vin} V a {fmt(vout, lang)} V, {fmt(i, lang)} A, commutazione a {fsw // 1000} kHz, ripple di "
                f"corrente 30 % della corrente d'uscita: quanta induttanza minima, in µH?",
                f"Dimensiona l'induttore (µH) di un convertitore step-down {vin} → {fmt(vout, lang)} V con "
                f"{fmt(i, lang)} A, {fsw // 1000} kHz e ondulazione del 30 %.",
                f"Che L serve (µH) per un buck {vin} V → {fmt(vout, lang)} V, carico {fmt(i, lang)} A, fsw "
                f"{fsw // 1000} kHz, ΔI = 30 % di Iout?"],
         "en": [f"A buck converter steps {vin} V down to {fmt(vout, lang)} V at {fmt(i, lang)} A, switching at "
                f"{fsw // 1000} kHz, with 30 % ripple current. What minimum inductance in µH?",
                f"Size the inductor (µH) of a {vin} → {fmt(vout, lang)} V buck, {fmt(i, lang)} A, {fsw // 1000} kHz, "
                f"30 % ripple."]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"D = Vout/Vin = {fmt(b['duty'], 'it')}; ΔI = 0,3·{fmt(i, 'it')} = {fmt(b['ripple_corrente_A'], 'it')} A.",
             f"L = (Vin − Vout)·D / (fsw·ΔI) = {fmt(b['L_minima_H'] * 1e6, 'it')} µH."]
    tools = [("elec_formula", {"name": "buck", "params": {"v_in": vin, "v_out": vout, "i_out_A": i,
                                                          "f_sw_Hz": fsw}})]
    return tpl, b["L_minima_H"] * 1e6, "uH", "µH", steps, tools, ho


FAMILIES = {f.__name__: f for f in (led, divider, rc_filter, battery, cable, three_phase, regulator, lc_res, buck_l)}


def generate(n: int, seed: int = 0, heldout: bool = False, **kw):
    return _generate(n, seed, heldout, catalog=FAMILIES, domain="elettrica", **kw)
