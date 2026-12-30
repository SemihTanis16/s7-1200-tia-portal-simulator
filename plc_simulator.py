#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
Siemens S7-1200 PLC Simülatörü — Tek Dosya (Bölüm 6–12, PDF Sayfa 178–380)
Toplam 65 simülasyon: 17 fonksiyon tanıtım şeması + 48 PLC uygulama örneği.

Kullanım:
  python plc_simulator.py          -> Tkinter Grafik Arayüz (VS Code Run ▶ varsayılanı)
  python plc_simulator.py --cli    -> Etkileşimli Terminal (CLI) Menüsü
  python plc_simulator.py --test   -> Tüm 65 simülasyonun otomatik doğrulama testi
"""

import argparse
import math
import sys
from dataclasses import dataclass
from typing import Any, Callable, List, Optional, Tuple


# =============================================================================
# 1. SIEMENS S7-1200 / IEC 61131-3 TEMEL BLOKLARI
# =============================================================================

class TP:
    """Darbe Zamanlayıcısı (Pulse Timer) — PDF s. 178-179."""

    def __init__(self, pt_ms: int = 1000) -> None:
        self.pt_ms = pt_ms
        self.et_ms = 0
        self.q = False
        self._running = False
        self._prev_in = False

    def __call__(self, inp: bool, dt_ms: int, pt_ms: Optional[int] = None) -> bool:
        if pt_ms is not None:
            self.pt_ms = pt_ms
        rising = inp and (not self._prev_in)
        self._prev_in = inp

        if (not self._running) and rising and self.pt_ms > 0:
            self._running = True
            self.q = True
            self.et_ms = 0

        if self._running:
            self.et_ms += dt_ms
            if self.et_ms >= self.pt_ms:
                self.et_ms = self.pt_ms
                self.q = False
                self._running = False
        elif not inp:
            self.et_ms = 0
        return self.q

    def reset(self) -> None:
        self.et_ms = 0
        self.q = False
        self._running = False
        self._prev_in = False


class TON:
    """Çekmede Gecikmeli Zamanlayıcı (On-Delay) — PDF s. 180-181."""

    def __init__(self, pt_ms: int = 1000) -> None:
        self.pt_ms = pt_ms
        self.et_ms = 0
        self.q = False

    def __call__(self, inp: bool, dt_ms: int, pt_ms: Optional[int] = None) -> bool:
        if pt_ms is not None:
            self.pt_ms = pt_ms
        if not inp:
            self.et_ms = 0
            self.q = False
        else:
            self.et_ms = min(self.pt_ms, self.et_ms + dt_ms)
            self.q = self.et_ms >= self.pt_ms
        return self.q

    def reset(self) -> None:
        self.et_ms = 0
        self.q = False


class TOF:
    """Düşmede Gecikmeli Zamanlayıcı (Off-Delay) — PDF s. 182-183."""

    def __init__(self, pt_ms: int = 1000) -> None:
        self.pt_ms = pt_ms
        self.et_ms = 0
        self.q = False
        self._active = False

    def __call__(self, inp: bool, dt_ms: int, pt_ms: Optional[int] = None) -> bool:
        if pt_ms is not None:
            self.pt_ms = pt_ms
        if inp:
            self.q = True
            self.et_ms = 0
            self._active = True
        elif self._active:
            self.et_ms = min(self.pt_ms, self.et_ms + dt_ms)
            if self.et_ms >= self.pt_ms:
                self.q = False
                self._active = False
        return self.q

    def reset(self) -> None:
        self.et_ms = 0
        self.q = False
        self._active = False


class TONR:
    """Kalıcı Çekmede Gecikmeli Zamanlayıcı (Retentive On-Delay) — PDF s. 184-185."""

    def __init__(self, pt_ms: int = 1000) -> None:
        self.pt_ms = pt_ms
        self.et_ms = 0
        self.q = False

    def __call__(self, inp: bool, r: bool, dt_ms: int, pt_ms: Optional[int] = None) -> bool:
        if pt_ms is not None:
            self.pt_ms = pt_ms
        if r:
            self.et_ms = 0
            self.q = False
        else:
            if inp:
                self.et_ms = min(self.pt_ms, self.et_ms + dt_ms)
            self.q = self.et_ms >= self.pt_ms
        return self.q

    def reset(self) -> None:
        self.et_ms = 0
        self.q = False


class CTU:
    """Yukarı Sayıcı — PDF s. 196-197."""

    def __init__(self, pv: int = 1) -> None:
        self.pv = pv
        self.cv = 0
        self.q = False
        self._prev_cu = False

    def __call__(self, cu: bool, r: bool, pv: Optional[int] = None) -> bool:
        if pv is not None:
            self.pv = pv
        rising = cu and (not self._prev_cu)
        self._prev_cu = cu
        if r:
            self.cv = 0
        elif rising:
            self.cv += 1
        self.q = self.cv >= self.pv
        return self.q

    def reset(self) -> None:
        self.cv = 0
        self.q = False
        self._prev_cu = False


class CTD:
    """Aşağı Sayıcı — PDF s. 198-199."""

    def __init__(self, pv: int = 1) -> None:
        self.pv = pv
        self.cv = 0
        self.q = True
        self._prev_cd = False

    def __call__(self, cd: bool, ld: bool, pv: Optional[int] = None) -> bool:
        if pv is not None:
            self.pv = pv
        rising = cd and (not self._prev_cd)
        self._prev_cd = cd
        if ld:
            self.cv = self.pv
        elif rising:
            self.cv -= 1
        self.q = self.cv <= 0
        return self.q

    def reset(self) -> None:
        self.cv = 0
        self.q = True
        self._prev_cd = False


class CTUD:
    """Yukarı-Aşağı Sayıcı — PDF s. 200-201."""

    def __init__(self, pv: int = 1) -> None:
        self.pv = pv
        self.cv = 0
        self.qu = False
        self.qd = True
        self._prev_cu = False
        self._prev_cd = False

    def __call__(self, cu: bool, cd: bool, r: bool, ld: bool, pv: Optional[int] = None) -> Tuple[bool, bool]:
        if pv is not None:
            self.pv = pv
        r_cu = cu and (not self._prev_cu)
        r_cd = cd and (not self._prev_cd)
        self._prev_cu = cu
        self._prev_cd = cd
        if r:
            self.cv = 0
        elif ld:
            self.cv = self.pv
        else:
            if r_cu and not r_cd:
                self.cv += 1
            elif r_cd and not r_cu:
                self.cv -= 1
        self.qu = self.cv >= self.pv
        self.qd = self.cv <= 0
        return self.qu, self.qd

    def reset(self) -> None:
        self.cv = 0
        self.qu = False
        self.qd = True
        self._prev_cu = False
        self._prev_cd = False


class SR:
    """R1-Baskın Set/Reset Flip-Flop — PDF s. 158-159."""

    def __init__(self, initial: bool = False) -> None:
        self.q = initial

    def __call__(self, s: bool, r1: bool) -> bool:
        if r1:
            self.q = False
        elif s:
            self.q = True
        return self.q


class P_EDGE:
    """Pozitif Kenar Algılama (P_TRIG / |P|)."""

    def __init__(self, initial: bool = False) -> None:
        self._prev = initial

    def __call__(self, clk: bool) -> bool:
        out = clk and (not self._prev)
        self._prev = clk
        return out


class N_EDGE:
    """Negatif Kenar Algılama (N_TRIG / |N|)."""

    def __init__(self, initial: bool = False) -> None:
        self._prev = initial

    def __call__(self, clk: bool) -> bool:
        out = (not clk) and self._prev
        self._prev = clk
        return out


def norm_x(min_v: float, val: float, max_v: float) -> float:
    return (val - min_v) / (max_v - min_v)


def scale_x(min_v: float, val: float, max_v: float, as_int: bool = False) -> Any:
    res = val * (max_v - min_v) + min_v
    return int(round(res)) if as_int else res


# =============================================================================
# 2. SİMÜLASYON TEMEL SINIFI VE ETİKET TANIMI
# =============================================================================

@dataclass(frozen=True)
class TagSpec:
    key: str
    label: str
    addr: str
    kind: str = "bool"          # "bool", "int", "float", "str"
    default: Any = False
    min_val: float = 0
    max_val: float = 100
    is_nc: bool = False         # True => normalde kapalı (1=Normal, 0=Basılı/Arıza)
    color: str = "green"        # LED rengi: green, red, amber, blue


class SimBase:
    chapter: str = ""
    code: str = ""
    title: str = ""
    pages: str = ""
    description: str = ""
    inputs: List[TagSpec] = []
    outputs: List[TagSpec] = []
    internals: List[TagSpec] = []

    def __init__(self) -> None:
        self.time_ms: int = 0
        self.reset()

    def reset(self) -> None:
        self.time_ms = 0
        for t in self.inputs:
            setattr(self, t.key, t.default)
        for t in self.outputs:
            setattr(self, t.key, t.default)
        for t in self.internals:
            setattr(self, t.key, t.default)
        self._init_blocks()

    def _init_blocks(self) -> None:
        pass

    def scan(self, dt_ms: int = 100) -> None:
        self.time_ms += dt_ms
        self._step(dt_ms)

    def _step(self, dt_ms: int) -> None:
        raise NotImplementedError

    def run_ms(self, total_ms: int, dt_ms: int = 100) -> None:
        rem = total_ms
        while rem > 0:
            step = min(dt_ms, rem)
            self.scan(step)
            rem -= step

    def snapshot(self) -> dict:
        return {
            "t_ms": self.time_ms,
            "inputs": {t.key: getattr(self, t.key) for t in self.inputs},
            "outputs": {t.key: getattr(self, t.key) for t in self.outputs},
            "internals": {t.key: getattr(self, t.key) for t in self.internals},
        }

    def set_tag(self, name: str, raw: str) -> Tuple[bool, str]:
        low = name.lower().lstrip("%")
        for t in self.inputs:
            if low in (t.key.lower(), t.addr.lower().lstrip("%"), t.label.lower()):
                try:
                    if t.kind == "bool":
                        val = raw.lower() in ("1", "true", "on", "evet", "e", "t", "ac")
                    elif t.kind == "int":
                        val = int(float(raw))
                    elif t.kind == "float":
                        val = float(raw)
                    else:
                        val = raw
                    setattr(self, t.key, val)
                    return True, f"{t.label} ({t.addr}) = {val}"
                except ValueError:
                    return False, f"Geçersiz değer: {raw} (beklenen tip: {t.kind})"
        return False, f"Bilinmeyen giriş etiketi: {name}"

    def test(self) -> None:
        raise NotImplementedError


# =============================================================================
# 3. BÖLÜM 6 — ZAMANLAMA FONKSİYONLARI (4 Fonksiyon + 5 Örnek = 9 Simülasyon)
# =============================================================================

class Ch06Fn01TP(SimBase):
    chapter = "6. Zamanlama Fonksiyonları"
    code = "6.F1"
    title = "TP (Darbe) Zamanlayıcısı"
    pages = "s. 178-179"
    description = "Buton (%I0.0) yükselen kenarıyla Lamba (%Q0.0) PT=10s boyunca yanar; süre bitmeden gelen yeni darbeler süreyi etkilemez."
    inputs = [TagSpec("buton", "Buton", "%I0.0", "bool", False)]
    outputs = [TagSpec("lamba", "Lamba", "%Q0.0", "bool", False)]
    internals = [TagSpec("z1_et", "Z1.ET (ms)", "%DB2.ET", "int", 0)]

    def _init_blocks(self) -> None:
        self.z1 = TP(10000)

    def _step(self, dt_ms: int) -> None:
        self.lamba = self.z1(self.buton, dt_ms)
        self.z1_et = self.z1.et_ms

    def test(self) -> None:
        self.reset()
        self.buton = True
        self.scan(100)
        assert self.lamba is True and self.z1_et == 100
        self.buton = False
        self.run_ms(5000, 100)
        assert self.lamba is True
        # Süre dolmadan yeniden basma süreyi uzatmamalı
        self.buton = True
        self.scan(100)
        self.buton = False
        self.run_ms(4800, 100)
        assert self.lamba is False and self.z1_et == 10000
        self.scan(100)
        assert self.z1_et == 0


class Ch06Fn02TON(SimBase):
    chapter = "6. Zamanlama Fonksiyonları"
    code = "6.F2"
    title = "TON (Çekmede Gecikmeli) Zamanlayıcısı"
    pages = "s. 180-181"
    description = "Buton (%I0.0) 10 saniye boyunca kesintisiz basılı tutulduğunda Lamba (%Q0.0) yanar; bırakılınca anında söner."
    inputs = [TagSpec("buton", "Buton", "%I0.0", "bool", False)]
    outputs = [TagSpec("lamba", "Lamba", "%Q0.0", "bool", False)]
    internals = [TagSpec("z1_et", "Z1.ET (ms)", "%DB2.ET", "int", 0)]

    def _init_blocks(self) -> None:
        self.z1 = TON(10000)

    def _step(self, dt_ms: int) -> None:
        self.lamba = self.z1(self.buton, dt_ms)
        self.z1_et = self.z1.et_ms

    def test(self) -> None:
        self.reset()
        self.buton = True
        self.run_ms(5000, 100)
        assert self.lamba is False and self.z1_et == 5000
        self.buton = False
        self.scan(100)
        assert self.z1_et == 0 and self.lamba is False
        self.buton = True
        self.run_ms(10000, 100)
        assert self.lamba is True and self.z1_et == 10000
        self.buton = False
        self.scan(100)
        assert self.lamba is False and self.z1_et == 0


class Ch06Fn03TOF(SimBase):
    chapter = "6. Zamanlama Fonksiyonları"
    code = "6.F3"
    title = "TOF (Düşmede Gecikmeli) Zamanlayıcısı"
    pages = "s. 182-183"
    description = "Buton (%I0.0) basılınca Lamba (%Q0.0) hemen yanar; bırakıldıktan 10 saniye sonra söner."
    inputs = [TagSpec("buton", "Buton", "%I0.0", "bool", False)]
    outputs = [TagSpec("lamba", "Lamba", "%Q0.0", "bool", False)]
    internals = [TagSpec("z1_et", "Z1.ET (ms)", "%DB2.ET", "int", 0)]

    def _init_blocks(self) -> None:
        self.z1 = TOF(10000)

    def _step(self, dt_ms: int) -> None:
        self.lamba = self.z1(self.buton, dt_ms)
        self.z1_et = self.z1.et_ms

    def test(self) -> None:
        self.reset()
        self.buton = True
        self.scan(100)
        assert self.lamba is True and self.z1_et == 0
        self.buton = False
        self.run_ms(5000, 100)
        assert self.lamba is True and self.z1_et == 5000
        # Süre dolmadan yeniden basılırsa ET sıfırlanır
        self.buton = True
        self.scan(100)
        assert self.lamba is True and self.z1_et == 0
        self.buton = False
        self.run_ms(10000, 100)
        assert self.lamba is False and self.z1_et == 10000


class Ch06Fn04TONR(SimBase):
    chapter = "6. Zamanlama Fonksiyonları"
    code = "6.F4"
    title = "TONR (Kalıcı Toplayıcı) Zamanlayıcısı"
    pages = "s. 184-185"
    description = "Buton (%I0.0) basılı kaldığı süreler toplanır; toplam 10s olduğunda Lamba (%Q0.0) yanar ve Reset (%I0.1) ile sıfırlanır."
    inputs = [
        TagSpec("buton", "Buton", "%I0.0", "bool", False),
        TagSpec("reset_in", "Reset", "%I0.1", "bool", False),
    ]
    outputs = [TagSpec("lamba", "Lamba", "%Q0.0", "bool", False)]
    internals = [TagSpec("z1_et", "Z1.ET (ms)", "%DB1.ET", "int", 0)]

    def _init_blocks(self) -> None:
        self.z1 = TONR(10000)

    def _step(self, dt_ms: int) -> None:
        self.lamba = self.z1(self.buton, self.reset_in, dt_ms)
        self.z1_et = self.z1.et_ms

    def test(self) -> None:
        self.reset()
        self.buton = True
        self.run_ms(4000, 100)
        self.buton = False
        self.run_ms(2000, 100)
        assert self.z1_et == 4000 and self.lamba is False
        self.buton = True
        self.run_ms(6000, 100)
        assert self.z1_et == 10000 and self.lamba is True
        self.buton = False
        self.scan(100)
        assert self.lamba is True
        self.reset_in = True
        self.scan(100)
        assert self.lamba is False and self.z1_et == 0


class Ch06Ex01HidrolikPres(SimBase):
    chapter = "6. Zamanlama Fonksiyonları"
    code = "6.Ö1"
    title = "Örnek 1: Hidrolik Pres (3s Bekleme)"
    pages = "s. 186-187"
    description = "Start (%I0.0) ve Pres_yukarıda (%I0.1) iken pres aşağı iner (%Q0.0). Aşağıya (%I0.2) ulaştıktan 3s sonra yukarı çıkar (%Q0.1)."
    inputs = [
        TagSpec("start", "Start", "%I0.0", "bool", False),
        TagSpec("pres_yukarida", "Pres_yukarida", "%I0.1", "bool", True),
        TagSpec("pres_asagida", "Pres_asagida", "%I0.2", "bool", False),
    ]
    outputs = [
        TagSpec("pres_asagi", "Pres_asagi", "%Q0.0", "bool", False),
        TagSpec("pres_yukari", "Pres_yukari", "%Q0.1", "bool", False),
    ]
    internals = [TagSpec("bekleme_et", "Bekleme.ET (ms)", "%DB2.ET", "int", 0)]

    def _init_blocks(self) -> None:
        self.sr_asagi = SR()
        self.sr_yukari = SR()
        self.ton_bekleme = TON(3000)

    def _step(self, dt_ms: int) -> None:
        self.ton_bekleme(self.pres_asagida, dt_ms)
        self.bekleme_et = self.ton_bekleme.et_ms
        self.pres_asagi = self.sr_asagi(self.start and self.pres_yukarida, self.ton_bekleme.q)
        self.pres_yukari = self.sr_yukari(self.ton_bekleme.q, self.pres_yukarida)

    def test(self) -> None:
        self.reset()
        self.start = True
        self.scan(100)
        self.start = False
        assert self.pres_asagi is True and self.pres_yukari is False
        self.pres_yukarida = False
        self.pres_asagida = True
        self.run_ms(2900, 100)
        assert self.pres_asagi is True and self.pres_yukari is False
        self.scan(100)
        assert self.pres_asagi is False and self.pres_yukari is True
        self.pres_asagida = False
        self.pres_yukarida = True
        self.scan(100)
        assert self.pres_yukari is False


class Ch06Ex02KaynakHavalandirma(SimBase):
    chapter = "6. Zamanlama Fonksiyonları"
    code = "6.Ö2"
    title = "Örnek 2: Kaynak Odası Havalandırma"
    pages = "s. 188-189"
    description = "Odaya girildiğinde (%I0.0) havalandırma (%Q0.0) hemen çalışır; çıkıldıktan 5s sonra (TOF) durur."
    inputs = [TagSpec("hareket_sensoru", "Hareket_sensoru", "%I0.0", "bool", False)]
    outputs = [TagSpec("havalandirma", "Havalandirma", "%Q0.0", "bool", False)]
    internals = [TagSpec("kapama_et", "Kapama.ET (ms)", "%DB3.ET", "int", 0)]

    def _init_blocks(self) -> None:
        self.tof = TOF(5000)

    def _step(self, dt_ms: int) -> None:
        self.havalandirma = self.tof(self.hareket_sensoru, dt_ms)
        self.kapama_et = self.tof.et_ms

    def test(self) -> None:
        self.reset()
        self.hareket_sensoru = True
        self.scan(100)
        assert self.havalandirma is True
        self.hareket_sensoru = False
        self.run_ms(4900, 100)
        assert self.havalandirma is True
        self.scan(100)
        assert self.havalandirma is False


class Ch06Ex03Darbe1Hz(SimBase):
    chapter = "6. Zamanlama Fonksiyonları"
    code = "6.Ö3"
    title = "Örnek 3: 1 Hz Darbe Üretimi"
    pages = "s. 190-191"
    description = "S1 (%I0.0) açıldığında çıkış lambası A (%Q0.0) 500ms ON / 500ms OFF (1 Hz) yanıp söner."
    inputs = [TagSpec("s1", "S1", "%I0.0", "bool", False)]
    outputs = [TagSpec("a", "A (Lamba)", "%Q0.0", "bool", False)]
    internals = [
        TagSpec("yanma_et", "Yanma.ET (ms)", "%DB4.ET", "int", 0),
        TagSpec("sonme_et", "Sonme.ET (ms)", "%DB5.ET", "int", 0),
    ]

    def _init_blocks(self) -> None:
        self.tp_yanma = TP(500)
        self.tp_sonme = TP(500)
        self.tp_sonme._prev_in = True  # Başlangıçta sönme bloğu tetiklenmesin

    def _step(self, dt_ms: int) -> None:
        self.a = self.tp_yanma(self.s1 and (not self.tp_sonme.q), dt_ms)
        self.tp_sonme(not self.tp_yanma.q, dt_ms)
        self.yanma_et = self.tp_yanma.et_ms
        self.sonme_et = self.tp_sonme.et_ms

    def test(self) -> None:
        self.reset()
        self.s1 = True
        self.run_ms(400, 100)
        assert self.a is True
        self.scan(100)
        assert self.a is False
        self.run_ms(400, 100)
        assert self.a is False
        self.run_ms(200, 100)
        assert self.a is True
        self.s1 = False
        self.run_ms(1000, 100)
        assert self.a is False


class Ch06Ex04YildizUcgen(SimBase):
    chapter = "6. Zamanlama Fonksiyonları"
    code = "6.Ö4"
    title = "Örnek 4: Yıldız-Üçgen Yol Verme"
    pages = "s. 192-193"
    description = "Start (%I0.0) ile şebeke (K1) + yıldız (K2) devreye girer; 5s sonra K2 açılır ve üçgen (K3) kapanır. Stop (%I0.1) ve F2 (%I0.2) normalde kapalıdır (1=Normal, 0=Basılı/Arıza)."
    inputs = [
        TagSpec("start", "Start", "%I0.0", "bool", False),
        TagSpec("stop", "Stop (NC)", "%I0.1", "bool", True, is_nc=True),
        TagSpec("f2", "F2 Termik (NC)", "%I0.2", "bool", True, is_nc=True),
    ]
    outputs = [
        TagSpec("k1", "K1 (Şebeke)", "%Q0.0", "bool", False),
        TagSpec("k2", "K2 (Yıldız)", "%Q0.1", "bool", False, color="amber"),
        TagSpec("k3", "K3 (Üçgen)", "%Q0.2", "bool", False, color="blue"),
    ]
    internals = [TagSpec("gecis_et", "Geçiş.ET (ms)", "%DB6.ET", "int", 0)]

    def _init_blocks(self) -> None:
        self.sr_k1 = SR()
        self.sr_k2 = SR()
        self.sr_k3 = SR()
        self.ton = TON(5000)

    def _step(self, dt_ms: int) -> None:
        stop_cond = (not self.stop) or (not self.f2)
        self.k1 = self.sr_k1(self.start, stop_cond)
        self.ton(self.k1, dt_ms)
        self.gecis_et = self.ton.et_ms
        self.k2 = self.sr_k2(self.k1 and (not self.ton.q), self.ton.q or stop_cond)
        self.k3 = self.sr_k3(self.k1 and self.ton.q, stop_cond)

    def test(self) -> None:
        self.reset()
        self.start = True
        self.scan(100)
        self.start = False
        assert self.k1 is True and self.k2 is True and self.k3 is False
        self.run_ms(4800, 100)
        assert self.k2 is True and self.k3 is False
        self.scan(100)
        assert self.k1 is True and self.k2 is False and self.k3 is True
        self.f2 = False
        self.scan(100)
        assert self.k1 is False and self.k2 is False and self.k3 is False


class Ch06Ex05KesikliMotorSure(SimBase):
    chapter = "6. Zamanlama Fonksiyonları"
    code = "6.Ö5"
    title = "Örnek 5: Kesikli Motor Süre Toplama"
    pages = "s. 194-195"
    description = "A (%I0.0) basılıyken Motor (%Q0.0) çalışır; toplam çalışma süresi 10s olunca Lamba (%Q0.1) yanar. Reset (%I0.1) süreyi sıfırlar."
    inputs = [
        TagSpec("a", "A Butonu", "%I0.0", "bool", False),
        TagSpec("reset_in", "Reset", "%I0.1", "bool", False),
    ]
    outputs = [
        TagSpec("motor", "Motor", "%Q0.0", "bool", False),
        TagSpec("lamba", "Lamba", "%Q0.1", "bool", False, color="amber"),
    ]
    internals = [TagSpec("sure_et", "Süre.ET (ms)", "%DB7.ET", "int", 0)]

    def _init_blocks(self) -> None:
        self.tonr = TONR(10000)

    def _step(self, dt_ms: int) -> None:
        self.motor = self.a
        self.lamba = self.tonr(self.motor, self.reset_in, dt_ms)
        self.sure_et = self.tonr.et_ms

    def test(self) -> None:
        self.reset()
        self.a = True
        self.run_ms(4000, 100)
        self.a = False
        self.run_ms(1000, 100)
        assert self.motor is False and self.lamba is False and self.sure_et == 4000
        self.a = True
        self.run_ms(6000, 100)
        assert self.lamba is True
        self.reset_in = True
        self.scan(100)
        assert self.lamba is False and self.sure_et == 0


# =============================================================================
# 4. BÖLÜM 7 — SAYMA FONKSİYONLARI (3 Fonksiyon + 6 Örnek = 9 Simülasyon)
# =============================================================================

class Ch07Fn01CTU(SimBase):
    chapter = "7. Sayma Fonksiyonları"
    code = "7.F1"
    title = "CTU (Yukarı Sayıcı)"
    pages = "s. 196-197"
    description = "Yukarı (%I0.0) her yükselen kenarda sayacı 1 artırır; CV >= 3 olunca Lamba1 (%Q0.0) yanar. Reset (%I0.2) sıfırlar."
    inputs = [
        TagSpec("yukari", "Yukari (CU)", "%I0.0", "bool", False),
        TagSpec("reset_in", "Reset (R)", "%I0.2", "bool", False),
    ]
    outputs = [TagSpec("lamba1", "Lamba1", "%Q0.0", "bool", False)]
    internals = [TagSpec("cv", "S1.CV (PV=3)", "%DB8.CV", "int", 0)]

    def _init_blocks(self) -> None:
        self.ctu = CTU(3)

    def _step(self, dt_ms: int) -> None:
        self.lamba1 = self.ctu(self.yukari, self.reset_in)
        self.cv = self.ctu.cv

    def test(self) -> None:
        self.reset()
        for i in range(1, 4):
            self.yukari = True; self.scan(100)
            self.yukari = False; self.scan(100)
            assert self.cv == i
        assert self.lamba1 is True
        self.reset_in = True; self.scan(100)
        assert self.cv == 0 and self.lamba1 is False


class Ch07Fn02CTD(SimBase):
    chapter = "7. Sayma Fonksiyonları"
    code = "7.F2"
    title = "CTD (Aşağı Sayıcı)"
    pages = "s. 198-199"
    description = "Yükle (%I0.5) ile PV=3 yüklenir; Aşağı (%I0.3) her yükselen kenarda 1 azaltır; CV <= 0 olunca Lamba (%Q0.5) yanar."
    inputs = [
        TagSpec("asagi", "Asagi (CD)", "%I0.3", "bool", False),
        TagSpec("yukle", "Yukle (LD)", "%I0.5", "bool", False),
    ]
    outputs = [TagSpec("lamba", "Lamba", "%Q0.5", "bool", True)]
    internals = [TagSpec("cv", "S5.CV (PV=3)", "%DB3.CV", "int", 0)]

    def _init_blocks(self) -> None:
        self.ctd = CTD(3)

    def _step(self, dt_ms: int) -> None:
        self.lamba = self.ctd(self.asagi, self.yukle)
        self.cv = self.ctd.cv

    def test(self) -> None:
        self.reset()
        self.yukle = True; self.scan(100)
        self.yukle = False; self.scan(100)
        assert self.cv == 3 and self.lamba is False
        for expected in (2, 1, 0):
            self.asagi = True; self.scan(100)
            self.asagi = False; self.scan(100)
            assert self.cv == expected
        assert self.lamba is True


class Ch07Fn03CTUD(SimBase):
    chapter = "7. Sayma Fonksiyonları"
    code = "7.F3"
    title = "CTUD (Yukarı-Aşağı Sayıcı)"
    pages = "s. 200-201"
    description = "Yukarı (%I0.2) artırır, Aşağı (%I0.3) azaltır, Reset (%I0.4) sıfırlar, Yükle (%I0.5) PV=4 yükler. QU->Lamba, QD->Lamba2."
    inputs = [
        TagSpec("yukari", "Yukari (CU)", "%I0.2", "bool", False),
        TagSpec("asagi", "Asagi (CD)", "%I0.3", "bool", False),
        TagSpec("reset_in", "Reset (R)", "%I0.4", "bool", False),
        TagSpec("yukle", "Yukle (LD)", "%I0.5", "bool", False),
    ]
    outputs = [
        TagSpec("lamba", "Lamba (QU>=4)", "%Q0.5", "bool", False),
        TagSpec("lamba2", "Lamba2 (QD<=0)", "%Q0.6", "bool", True, color="amber"),
    ]
    internals = [TagSpec("cv", "S1.CV (PV=4)", "%DB2.CV", "int", 0)]

    def _init_blocks(self) -> None:
        self.ctud = CTUD(4)

    def _step(self, dt_ms: int) -> None:
        self.lamba, self.lamba2 = self.ctud(self.yukari, self.asagi, self.reset_in, self.yukle)
        self.cv = self.ctud.cv

    def test(self) -> None:
        self.reset()
        for _ in range(4):
            self.yukari = True; self.scan(100)
            self.yukari = False; self.scan(100)
        assert self.cv == 4 and self.lamba is True and self.lamba2 is False
        self.asagi = True; self.scan(100)
        self.asagi = False; self.scan(100)
        assert self.cv == 3 and self.lamba is False
        self.reset_in = True; self.scan(100)
        assert self.cv == 0 and self.lamba2 is True


class Ch07Ex01BesBasistaLamba(SimBase):
    chapter = "7. Sayma Fonksiyonları"
    code = "7.Ö1"
    title = "Örnek 1: 5 Basışta 10 Saniye Yanan Lamba"
    pages = "s. 202-203"
    description = "Butona (%I0.0) 5 kez basılınca Lamba (%Q0.0) 10 saniye yanar, sonra söner ve sistem ilk haline döner."
    inputs = [TagSpec("buton", "Buton", "%I0.0", "bool", False)]
    outputs = [TagSpec("lamba", "Lamba", "%Q0.0", "bool", False)]
    internals = [
        TagSpec("cv", "C1.CV (PV=5)", "%DB4.CV", "int", 0),
        TagSpec("tof_et", "Z1.ET (ms)", "%DB3.ET", "int", 0),
    ]

    def _init_blocks(self) -> None:
        self.ctu = CTU(5)
        self.n_lamba = N_EDGE()
        self.p_ctu = P_EDGE()
        self.tof = TOF(10000)

    def _step(self, dt_ms: int) -> None:
        r_ctu = self.n_lamba(self.lamba)
        ctu_q = self.ctu(self.buton, r_ctu)
        trig = self.p_ctu(ctu_q)
        self.lamba = self.tof(trig, dt_ms)
        self.cv = self.ctu.cv
        self.tof_et = self.tof.et_ms

    def test(self) -> None:
        self.reset()
        for _ in range(5):
            self.buton = True; self.scan(100)
            self.buton = False; self.scan(100)
        assert self.cv == 5 and self.lamba is True
        self.run_ms(9900, 100)
        assert self.lamba is False
        self.scan(100)
        assert self.cv == 0


class Ch07Ex02YirmiPaketliDepo(SimBase):
    chapter = "7. Sayma Fonksiyonları"
    code = "7.Ö2"
    title = "Örnek 2: 20 Paketli Depo Takibi"
    pages = "s. 204-205"
    description = "Reset (%I0.1) ile 20 paket yüklenir. Paket_al (%I0.0) taşıma sistemini (%Q0.0) başlatır; sensör (%I0.2) paketi sayar. Paket bitince Lamba (%Q0.1) yanar. (PDF notu: NW1'deki C2.QD, CTD.Q çıkışıdır.)"
    inputs = [
        TagSpec("paket_al", "Paket_al", "%I0.0", "bool", False),
        TagSpec("reset_in", "Reset (20 Yükle)", "%I0.1", "bool", False),
        TagSpec("paket_tasindi", "Paket_tasindi_sensoru", "%I0.2", "bool", False),
    ]
    outputs = [
        TagSpec("tasima_sistemi", "Paket_tasima_sistemi", "%Q0.0", "bool", False),
        TagSpec("lamba", "Lamba (Boş)", "%Q0.1", "bool", True, color="red"),
    ]
    internals = [TagSpec("kalan", "C2.CV (Kalan)", "%DB1.CV", "int", 0)]

    def _init_blocks(self) -> None:
        self.ctd = CTD(20)
        self.sr = SR()
        self.p_al = P_EDGE()
        self.p_sens = P_EDGE()

    def _step(self, dt_ms: int) -> None:
        s = self.p_al(self.paket_al) and (not self.ctd.q)
        r = self.p_sens(self.paket_tasindi)
        self.tasima_sistemi = self.sr(s, r)
        self.lamba = self.ctd(self.paket_tasindi, self.reset_in)
        self.kalan = self.ctd.cv

    def test(self) -> None:
        self.reset()
        self.reset_in = True; self.scan(100)
        self.reset_in = False; self.scan(100)
        assert self.kalan == 20 and self.lamba is False
        for i in range(20):
            self.paket_al = True; self.scan(100)
            self.paket_al = False
            assert self.tasima_sistemi is True
            self.paket_tasindi = True; self.scan(100)
            self.paket_tasindi = False; self.scan(100)
            assert self.tasima_sistemi is False
        assert self.kalan == 0 and self.lamba is True
        self.paket_al = True; self.scan(100)
        assert self.tasima_sistemi is False


class Ch07Ex03AsansorKisiSayisi(SimBase):
    chapter = "7. Sayma Fonksiyonları"
    code = "7.Ö3"
    title = "Örnek 3: Asansör Kabini Kişi Sayısı"
    pages = "s. 206-207"
    description = "Sensör1 (%I0.1) girenleri, Sensör2 (%I0.2) çıkanları sayar. Kişi sayısı 0 veya >=10 ise Start (%I0.0) motoru (%Q0.0) çalıştıramaz."
    inputs = [
        TagSpec("start", "Start", "%I0.0", "bool", False),
        TagSpec("sensor1", "Sensör1 (Giren)", "%I0.1", "bool", False),
        TagSpec("sensor2", "Sensör2 (Çıkan)", "%I0.2", "bool", False),
        TagSpec("reset1", "Reset1 (CV=0)", "%M0.0", "bool", False),
        TagSpec("reset2", "Reset2 (CV=10)", "%M0.1", "bool", False),
    ]
    outputs = [TagSpec("motor", "Motor", "%Q0.0", "bool", False)]
    internals = [
        TagSpec("cv", "Kişi Sayısı (CV)", "%DB1.CV", "int", 0),
        TagSpec("on_kisi", "On_kisi (QU)", "%M0.2", "bool", False),
        TagSpec("sifir_kisi", "Sifir_kisi (QD)", "%M0.3", "bool", True),
    ]

    def _init_blocks(self) -> None:
        self.ctud = CTUD(10)

    def _step(self, dt_ms: int) -> None:
        self.on_kisi, self.sifir_kisi = self.ctud(self.sensor1, self.sensor2, self.reset1, self.reset2)
        self.cv = self.ctud.cv
        if self.on_kisi or self.sifir_kisi:
            self.motor = False
        elif self.start:
            self.motor = True

    def test(self) -> None:
        self.reset()
        self.start = True; self.scan(100); self.start = False
        assert self.motor is False  # 0 kişi iken çalışmaz
        self.sensor1 = True; self.scan(100); self.sensor1 = False; self.scan(100)
        assert self.cv == 1
        self.start = True; self.scan(100); self.start = False
        assert self.motor is True
        self.sensor2 = True; self.scan(100); self.sensor2 = False; self.scan(100)
        assert self.cv == 0 and self.sifir_kisi is True and self.motor is False  # 0 kişiye düşünce durur
        self.reset()
        for _ in range(9):
            self.sensor1 = True; self.scan(100); self.sensor1 = False; self.scan(100)
        self.start = True; self.scan(100); self.start = False
        assert self.cv == 9 and self.motor is True
        self.sensor1 = True; self.scan(100); self.sensor1 = False; self.scan(100)
        assert self.cv == 10 and self.on_kisi is True and self.motor is False  # 10 kişiye ulaşınca durur
        self.start = True; self.scan(100)
        assert self.motor is False  # 10 kişi iken çalışmaz


class Ch07Ex04ParcaGruplama(SimBase):
    chapter = "7. Sayma Fonksiyonları"
    code = "7.Ö4"
    title = "Örnek 4: Bant Parçalarını 5'li Gruplama"
    pages = "s. 208-209"
    description = "Sensör (%I0.0) parça algılayınca itme silindiri (%Q0.0) parçayı iter. 5 parça tamamlanınca gruplama silindiri (%Q0.1) grubu ileri iter."
    inputs = [
        TagSpec("sensor", "Sensör", "%I0.0", "bool", False),
        TagSpec("itme_ic", "itme_sil_iceride", "%I0.1", "bool", True),
        TagSpec("itme_dis", "itme_sil_disarida", "%I0.2", "bool", False),
        TagSpec("grup_ic", "gruplama_sil_iceride", "%I0.3", "bool", True),
        TagSpec("grup_dis", "gruplama_sil_disarida", "%I0.4", "bool", False),
    ]
    outputs = [
        TagSpec("itme_sil", "itme_sil_disari", "%Q0.0", "bool", False),
        TagSpec("grup_sil", "gruplama_sil_disari", "%Q0.1", "bool", False, color="blue"),
    ]
    internals = [TagSpec("parca_sayisi", "Parça Sayısı (PV=5)", "%DB9.CV", "int", 0)]

    def _init_blocks(self) -> None:
        self.sr_itme = SR()
        self.sr_grup = SR()
        self.ctu = CTU(5)

    def _step(self, dt_ms: int) -> None:
        self.itme_sil = self.sr_itme(self.sensor and self.itme_ic, self.itme_dis)
        self.ctu(self.itme_dis, self.grup_dis)
        self.parca_sayisi = self.ctu.cv
        self.grup_sil = self.sr_grup(self.ctu.q and self.itme_ic and self.grup_ic, self.grup_dis)

    def test(self) -> None:
        self.reset()
        for i in range(1, 6):
            self.sensor = True; self.scan(100); self.sensor = False
            assert self.itme_sil is True
            self.itme_ic = False; self.itme_dis = True; self.scan(100)
            assert self.itme_sil is False and self.parca_sayisi == i
            self.itme_dis = False; self.itme_ic = True; self.scan(100)
        assert self.grup_sil is True
        self.grup_ic = False; self.grup_dis = True; self.scan(100)
        assert self.grup_sil is False and self.parca_sayisi == 0


class Ch07Ex05SandikYikama(SimBase):
    chapter = "7. Sayma Fonksiyonları"
    code = "7.Ö5"
    title = "Örnek 5: Sandık Yıkama Havuzu (3 Batırma)"
    pages = "s. 210-211"
    description = "Start (%I0.0) ile sandık havuza 3 kez batırılır, her inişte 3s bekler, 3. çıkışta durur. Çalışma süresince Lamba (%Q0.2) yanar."
    inputs = [
        TagSpec("start", "Start", "%I0.0", "bool", False),
        TagSpec("sandik_asagida", "sandik_asagida", "%I0.1", "bool", False),
        TagSpec("sandik_yukarida", "sandik_yukarida", "%I0.2", "bool", True),
    ]
    outputs = [
        TagSpec("sandik_asagiya", "sandik_asagiya", "%Q0.0", "bool", False),
        TagSpec("sandik_yukariya", "sandik_yukariya", "%Q0.1", "bool", False, color="blue"),
        TagSpec("lamba", "Lamba", "%Q0.2", "bool", False, color="amber"),
    ]
    internals = [
        TagSpec("yikama_cv", "Yıkama Sayısı (PV=3)", "%DB2.CV", "int", 0),
        TagSpec("bekleme_et", "Bekleme.ET (ms)", "%DB1.ET", "int", 0),
    ]

    def _init_blocks(self) -> None:
        self.ctu = CTU(3)
        self.sr_lamba = SR()
        self.sr_asagi = SR()
        self.sr_yukari = SR()
        self.ton = TON(3000)

    def _step(self, dt_ms: int) -> None:
        # Not: Start ile yeni çevrim başlatılırken sayacın önce sıfırlanması için CTU önde değerlendirilir.
        self.ctu(self.sandik_asagida, self.start)
        self.yikama_cv = self.ctu.cv
        self.lamba = self.sr_lamba(self.start, self.ctu.q and self.sandik_yukarida)
        self.sandik_asagiya = self.sr_asagi(self.sandik_yukarida and self.lamba, self.sandik_asagida)
        self.ton(self.sandik_asagida, dt_ms)
        self.bekleme_et = self.ton.et_ms
        self.sandik_yukariya = self.sr_yukari(self.ton.q, self.sandik_yukarida)

    def test(self) -> None:
        self.reset()
        self.start = True; self.scan(100); self.start = False
        assert self.lamba is True and self.sandik_asagiya is True
        for c in range(1, 4):
            self.sandik_yukarida = False; self.sandik_asagida = True; self.scan(100)
            assert self.sandik_asagiya is False and self.yikama_cv == c
            self.run_ms(2900, 100)
            assert self.sandik_yukariya is True
            self.sandik_asagida = False; self.sandik_yukarida = True; self.scan(100)
            assert self.sandik_yukariya is False
            if c < 3:
                assert self.lamba is True and self.sandik_asagiya is True
            else:
                assert self.lamba is False and self.sandik_asagiya is False


class Ch07Ex06BeserliAmbalajlama(SimBase):
    chapter = "7. Sayma Fonksiyonları"
    code = "7.Ö6"
    title = "Örnek 6: 5'erli Ambalajlama ve Uyarı"
    pages = "s. 212-213"
    description = "Aç-kapa (%I0.0) açıkken yeni paket konunca bant (%Q0.0) çalışır. 5. parçada durur; 5s içinde paket değişmezse uyarı (%Q0.1) yanar. Stop (%I0.1) NC'dir."
    inputs = [
        TagSpec("ac_kapa", "ac_kapa", "%I0.0", "bool", False),
        TagSpec("stop", "stop (NC)", "%I0.1", "bool", True, is_nc=True),
        TagSpec("paket_yerinde", "paket_yerinde", "%I0.2", "bool", False),
        TagSpec("ariza_sensoru", "ariza_sensoru", "%I0.3", "bool", False),
        TagSpec("sayma_sensoru", "sayma_sensoru", "%I0.4", "bool", False),
    ]
    outputs = [
        TagSpec("bant_motoru", "bant_motoru", "%Q0.0", "bool", False),
        TagSpec("ariza_uyari", "ariza_uyari", "%Q0.1", "bool", False, color="red"),
        TagSpec("paket_yok", "paket_yerinde_degil", "%Q0.2", "bool", True, color="amber"),
    ]
    internals = [
        TagSpec("cv", "Parça Sayısı (PV=5)", "%DB1.CV", "int", 0),
        TagSpec("sure_et", "Kaldırma.ET (ms)", "%DB2.ET", "int", 0),
    ]

    def _init_blocks(self) -> None:
        self.p_paket = P_EDGE()
        self.ctu = CTU(5)
        self.sr_motor = SR()
        self.ton = TON(5000)

    def _step(self, dt_ms: int) -> None:
        self.paket_yok = not self.paket_yerinde
        kenar = self.p_paket(self.paket_yerinde)
        self.ctu(self.ac_kapa and self.sayma_sensoru, kenar or (not self.stop))
        self.cv = self.ctu.cv
        motor_hafiza = self.sr_motor(self.ac_kapa and kenar, self.ctu.q or (not self.stop))
        self.bant_motoru = motor_hafiza and (not self.ariza_sensoru)
        self.ariza_uyari = self.ton(self.ac_kapa and self.paket_yerinde and self.ctu.q, dt_ms)
        self.sure_et = self.ton.et_ms

    def test(self) -> None:
        self.reset()
        self.ac_kapa = True; self.paket_yerinde = True; self.scan(100)
        assert self.bant_motoru is True and self.paket_yok is False
        self.ariza_sensoru = True; self.scan(100)
        assert self.bant_motoru is False
        self.ariza_sensoru = False; self.scan(100)
        assert self.bant_motoru is True
        for _ in range(5):
            self.sayma_sensoru = True; self.scan(100)
            self.sayma_sensoru = False; self.scan(100)
        assert self.cv == 5 and self.bant_motoru is False
        self.run_ms(5000, 100)
        assert self.ariza_uyari is True
        self.paket_yerinde = False; self.scan(100)
        self.paket_yerinde = True; self.scan(100)
        assert self.cv == 0 and self.bant_motoru is True and self.ariza_uyari is False


# =============================================================================
# 5. BÖLÜM 8 — KARŞILAŞTIRICILAR VE TAŞIMA (3 Fonksiyon + 5 Örnek = 8 Simülasyon)
# =============================================================================

class Ch08Fn01Move(SimBase):
    chapter = "8. Karşılaştırıcılar ve Taşıma"
    code = "8.F1"
    title = "MOVE (Taşıma) Fonksiyonu"
    pages = "s. 214-215"
    description = "Buton1 (%M0.0) aktifken 50 değeri değer2 (%MW102) alanına aktarılır ve lamba1 (%Q0.0) yanar; buton bırakılınca değer2 50 olarak kalır."
    inputs = [
        TagSpec("buton1", "Buton1 (EN)", "%M0.0", "bool", False),
        TagSpec("in_val", "IN Değeri", "IN", "int", 50, -1000, 1000),
    ]
    outputs = [
        TagSpec("lamba1", "Lamba1 (ENO)", "%Q0.0", "bool", False),
        TagSpec("deger2", "değer2 (OUT1)", "%MW102", "int", 0),
    ]

    def _step(self, dt_ms: int) -> None:
        if self.buton1:
            self.deger2 = self.in_val
            self.lamba1 = True
        else:
            self.lamba1 = False

    def test(self) -> None:
        self.reset()
        self.scan(100)
        assert self.deger2 == 0 and self.lamba1 is False
        self.buton1 = True; self.scan(100)
        assert self.deger2 == 50 and self.lamba1 is True
        self.buton1 = False; self.scan(100)
        assert self.deger2 == 50 and self.lamba1 is False


class Ch08Fn02Karsilastiricilar(SimBase):
    chapter = "8. Karşılaştırıcılar ve Taşıma"
    code = "8.F2"
    title = "Temel Karşılaştırıcılar (==, <>, >, >=, <, <=)"
    pages = "s. 218-223"
    description = "sayı1 (%MW100) değerini 5 sabiti ile 6 farklı karşılaştırıcı blok üzerinden karşılaştırır."
    inputs = [TagSpec("sayi1", "sayı1", "%MW100", "int", 5, -20, 20)]
    outputs = [
        TagSpec("eq", "sayı1 == 5", "%Q0.0", "bool", False),
        TagSpec("ne", "sayı1 <> 5", "%Q0.1", "bool", False),
        TagSpec("gt", "sayı1 > 5", "%Q0.2", "bool", False),
        TagSpec("ge", "sayı1 >= 5", "%Q0.3", "bool", False),
        TagSpec("lt", "sayı1 < 5", "%Q0.4", "bool", False),
        TagSpec("le", "sayı1 <= 5", "%Q0.5", "bool", False),
    ]

    def _step(self, dt_ms: int) -> None:
        v = self.sayi1
        self.eq = v == 5
        self.ne = v != 5
        self.gt = v > 5
        self.ge = v >= 5
        self.lt = v < 5
        self.le = v <= 5

    def test(self) -> None:
        self.reset()
        self.sayi1 = 4; self.scan(100)
        assert (self.eq, self.ne, self.gt, self.ge, self.lt, self.le) == (False, True, False, False, True, True)
        self.sayi1 = 5; self.scan(100)
        assert (self.eq, self.ne, self.gt, self.ge, self.lt, self.le) == (True, False, False, True, False, True)
        self.sayi1 = 6; self.scan(100)
        assert (self.eq, self.ne, self.gt, self.ge, self.lt, self.le) == (False, True, True, True, False, False)


class Ch08Fn03InOutRange(SimBase):
    chapter = "8. Karşılaştırıcılar ve Taşıma"
    code = "8.F3"
    title = "IN_RANGE ve OUT_RANGE Fonksiyonları"
    pages = "s. 224-225"
    description = "sayı1 (%MW100) değerinin [0, 100] aralığında (IN_RANGE) veya dışında (OUT_RANGE) olduğunu denetler. (PDF s.224 metninde 'veya' yazsa da IEC kuralı MIN <= VAL <= MAX'tır.)"
    inputs = [TagSpec("sayi1", "sayı1", "%MW100", "int", 50, -50, 150)]
    outputs = [
        TagSpec("in_r", "IN_RANGE [0..100]", "%Q0.0", "bool", False),
        TagSpec("out_r", "OUT_RANGE [0..100]", "%Q0.1", "bool", False, color="amber"),
    ]

    def _step(self, dt_ms: int) -> None:
        self.in_r = 0 <= self.sayi1 <= 100
        self.out_r = (self.sayi1 < 0) or (self.sayi1 > 100)

    def test(self) -> None:
        self.reset()
        for v, exp_in in ((-1, False), (0, True), (50, True), (100, True), (101, False)):
            self.sayi1 = v; self.scan(100)
            assert self.in_r is exp_in and self.out_r is (not exp_in)


class Ch08Ex01AyarlanabilirAlarm(SimBase):
    chapter = "8. Karşılaştırıcılar ve Taşıma"
    code = "8.Ö1"
    title = "Örnek 1: 10/20/30s Ayarlanabilir Alarm"
    pages = "s. 216-217"
    description = "Aç-kapa (%I0.0) açıkken konum anahtarları (%I0.1..%I0.3) ile süre (10s/20s/30s) MD50'ye taşınır; süre dolunca zil (%Q0.0) çalar."
    inputs = [
        TagSpec("ac_kapa", "ac_kapa", "%I0.0", "bool", False),
        TagSpec("konum1", "anahtar_konum_1 (10s)", "%I0.1", "bool", True),
        TagSpec("konum2", "anahtar_konum_2 (20s)", "%I0.2", "bool", False),
        TagSpec("konum3", "anahtar_konum_3 (30s)", "%I0.3", "bool", False),
    ]
    outputs = [TagSpec("zil", "Zil", "%Q0.0", "bool", False, color="red")]
    internals = [
        TagSpec("sure", "Süre PT (ms)", "%MD50", "int", 0),
        TagSpec("et", "Zamanlayıcı.ET (ms)", "%DB1.ET", "int", 0),
    ]

    def _init_blocks(self) -> None:
        self.ton = TON(0)

    def _step(self, dt_ms: int) -> None:
        if self.ac_kapa:
            if self.konum1:
                self.sure = 10000
            if self.konum2:
                self.sure = 20000
            if self.konum3:
                self.sure = 30000
        self.zil = self.ton(self.ac_kapa and self.sure > 0, dt_ms, pt_ms=self.sure)
        self.et = self.ton.et_ms

    def test(self) -> None:
        self.reset()
        self.ac_kapa = True; self.konum1 = True; self.konum2 = False; self.konum3 = False
        self.run_ms(9900, 100)
        assert self.sure == 10000 and self.zil is False
        self.scan(100)
        assert self.zil is True
        self.ac_kapa = False; self.scan(100)
        self.konum1 = False; self.konum2 = True; self.ac_kapa = True
        self.run_ms(20000, 100)
        assert self.sure == 20000 and self.zil is True


class Ch08Ex02AralikKontrol(SimBase):
    chapter = "8. Karşılaştırıcılar ve Taşıma"
    code = "8.Ö2"
    title = "Örnek 2: IW0 [10..20] Aralığı Lamba"
    pages = "s. 226-228"
    description = "IW0 giriş kanalı 10 ile 20 (dahil) arasındayken lamba (%Q0.0) yanar. (a) >= ve <= ile, (b) IN_RANGE ile."
    inputs = [TagSpec("giris_kanali", "giriş_kanalı", "%IW0", "int", 15, 0, 30)]
    outputs = [
        TagSpec("lamba_a", "Lamba (a: >= ve <=)", "%Q0.0", "bool", False),
        TagSpec("lamba_b", "Lamba (b: IN_RANGE)", "%Q0.0(b)", "bool", False),
    ]

    def _step(self, dt_ms: int) -> None:
        self.lamba_a = (self.giris_kanali >= 10) and (self.giris_kanali <= 20)
        self.lamba_b = 10 <= self.giris_kanali <= 20

    def test(self) -> None:
        self.reset()
        for v, exp in ((9, False), (10, True), (15, True), (20, True), (21, False)):
            self.giris_kanali = v; self.scan(100)
            assert self.lamba_a is exp and self.lamba_b is exp


class Ch08Ex03OtoparkDoluluk(SimBase):
    chapter = "8. Karşılaştırıcılar ve Taşıma"
    code = "8.Ö3"
    title = "Örnek 3: 100 Araçlık Otopark Doluluk"
    pages = "s. 229-230"
    description = "Giriş (%I0.0) ve çıkış (%I0.1) sensörleriyle araçlar sayılır; boş, boş değil, yarı dolu (>=50), %90 dolu (>=90) ve tam dolu (100) ışıkları yakılır."
    inputs = [
        TagSpec("giris", "giriş_sensörü", "%I0.0", "bool", False),
        TagSpec("cikis", "çıkış_sensörü", "%I0.1", "bool", False),
    ]
    outputs = [
        TagSpec("bos", "boş (0)", "%Q0.0", "bool", True),
        TagSpec("bos_degil", "boş_değil (>0)", "%Q0.1", "bool", False, color="blue"),
        TagSpec("yari_dolu", "yarı_dolu (50..89)", "%Q0.2", "bool", False, color="amber"),
        TagSpec("yuzde90", "%90_dolu (90..99)", "%Q0.3", "bool", False, color="amber"),
        TagSpec("tam_dolu", "tam_dolu (>=100)", "%Q0.4", "bool", False, color="red"),
    ]
    internals = [TagSpec("arac_sayisi", "Araç Sayısı (CV)", "%DB1.CV", "int", 0)]

    def _init_blocks(self) -> None:
        self.ctud = CTUD(100)

    def _step(self, dt_ms: int) -> None:
        self.tam_dolu, self.bos = self.ctud(self.giris, self.cikis, False, False)
        cv = self.ctud.cv
        self.arac_sayisi = cv
        self.bos_degil = cv != 0
        # Not: %90_dolu önce hesaplanarak CV=90 geçişinde 1 taramalık çakışma önlenir.
        self.yuzde90 = (cv >= 90) and (not self.tam_dolu)
        self.yari_dolu = (cv >= 50) and (not self.yuzde90) and (not self.tam_dolu)

    def test(self) -> None:
        self.reset()
        self.scan(100)
        assert self.bos is True and self.bos_degil is False
        for _ in range(50):
            self.giris = True; self.scan(50); self.giris = False; self.scan(50)
        assert self.arac_sayisi == 50 and self.yari_dolu is True and self.yuzde90 is False
        for _ in range(40):
            self.giris = True; self.scan(50); self.giris = False; self.scan(50)
        assert self.arac_sayisi == 90 and self.yari_dolu is False and self.yuzde90 is True
        for _ in range(10):
            self.giris = True; self.scan(50); self.giris = False; self.scan(50)
        assert self.arac_sayisi == 100 and self.tam_dolu is True and self.yuzde90 is False


class Ch08Ex04SiraliIkiMotor(SimBase):
    chapter = "8. Karşılaştırıcılar ve Taşıma"
    code = "8.Ö4"
    title = "Örnek 4: Sıralı İki Motor (6s + 8s)"
    pages = "s. 231-232"
    description = "Başlatma (%I0.0) ile Motor1 (%Q0.0) 6s çalışır, ardından Motor2 (%Q0.1) 8s (6..14s arası) çalışır ve durur. Durdurma (%I0.1) sistemi anında durdurur."
    inputs = [
        TagSpec("baslatma", "başlatma", "%I0.0", "bool", False),
        TagSpec("durdurma", "durdurma", "%I0.1", "bool", False),
    ]
    outputs = [
        TagSpec("motor1", "motor1 (0..6s)", "%Q0.0", "bool", False),
        TagSpec("motor2", "motor2 (6..14s)", "%Q0.1", "bool", False, color="blue"),
    ]
    internals = [
        TagSpec("tag1", "Tag_1 (SR)", "%M0.0", "bool", False),
        TagSpec("sure", "Süre (ms)", "%MD100", "int", 0),
    ]

    def _init_blocks(self) -> None:
        self.sr = SR()
        self.ton = TON(14000)

    def _step(self, dt_ms: int) -> None:
        self.tag1 = self.sr(self.baslatma, self.durdurma)
        self.ton(self.tag1, dt_ms)
        self.sure = self.ton.et_ms
        self.motor1 = self.tag1 and (self.sure < 6000)
        self.motor2 = self.tag1 and (6000 <= self.sure < 14000)

    def test(self) -> None:
        self.reset()
        self.baslatma = True; self.scan(100); self.baslatma = False
        assert self.motor1 is True and self.motor2 is False
        self.run_ms(5900, 100)
        assert self.motor1 is False and self.motor2 is True
        self.run_ms(8000, 100)
        assert self.motor1 is False and self.motor2 is False
        self.durdurma = True; self.scan(100)
        assert self.tag1 is False and self.sure == 0


class Ch08Ex05TrafikIsiklari(SimBase):
    chapter = "8. Karşılaştırıcılar ve Taşıma"
    code = "8.Ö5"
    title = "Örnek 5: Kavşak Trafik Işıkları (64s)"
    pages = "s. 233-234"
    description = "64 saniyelik periyotta Yol 1 ve Yol 2 kırmızı/sarı/yeşil ışıkları otomatik olarak sırayla yanıp söner."
    inputs = []
    outputs = [
        TagSpec("kirmizi1", "Yol 1 Kırmızı", "%Q0.0", "bool", False, color="red"),
        TagSpec("sari1", "Yol 1 Sarı", "%Q0.1", "bool", False, color="amber"),
        TagSpec("yesil1", "Yol 1 Yeşil", "%Q0.2", "bool", True, color="green"),
        TagSpec("kirmizi2", "Yol 2 Kırmızı", "%Q0.3", "bool", True, color="red"),
        TagSpec("sari2", "Yol 2 Sarı", "%Q0.4", "bool", False, color="amber"),
        TagSpec("yesil2", "Yol 2 Yeşil", "%Q0.5", "bool", False, color="green"),
    ]
    internals = [TagSpec("sure", "Döngü Süresi (ms / 64000)", "%MD50", "int", 0)]

    def _init_blocks(self) -> None:
        self.z1 = TON(64000)

    def _step(self, dt_ms: int) -> None:
        self.z1(not self.z1.q, dt_ms)
        s = self.z1.et_ms
        self.sure = s
        self.yesil1 = s <= 32000
        self.sari1 = (32000 < s <= 36000) or (s > 60000)
        self.kirmizi1 = s > 36000
        self.kirmizi2 = (s <= 40000) or (s > 60000)
        self.sari2 = (36000 < s <= 40000) or (56000 < s <= 60000)
        self.yesil2 = 40000 < s <= 56000

    def test(self) -> None:
        self.reset()
        self.run_ms(10000, 1000)
        assert self.yesil1 is True and self.kirmizi2 is True
        self.run_ms(24000, 1000)  # t=34s
        assert self.sari1 is True and self.kirmizi2 is True
        self.run_ms(4000, 1000)   # t=38s
        assert self.kirmizi1 is True and self.kirmizi2 is True and self.sari2 is True
        self.run_ms(10000, 1000)  # t=48s
        assert self.kirmizi1 is True and self.yesil2 is True
        self.run_ms(14000, 1000)  # t=62s
        assert self.kirmizi1 is True and self.sari1 is True and self.kirmizi2 is True
        self.run_ms(3000, 1000)   # wrap
        assert self.sure < 5000 and self.yesil1 is True


# =============================================================================
# 6. BÖLÜM 9 — MATEMATİK FONKSİYONLARI (5 Fonksiyon + 7 Örnek = 12 Simülasyon)
# =============================================================================

class Ch09Fn01DortIslemMod(SimBase):
    chapter = "9. Matematik Fonksiyonları"
    code = "9.F1"
    title = "ADD, SUB, MUL, DIV ve MOD"
    pages = "s. 235-242, 245-246"
    description = "hesapla (%I0.0) basılıyken sayı1 (%MW100) ve sayı2 (%MW102) üzerinde dört işlem ve mod alma hesaplanır."
    inputs = [
        TagSpec("hesapla", "hesapla (EN)", "%I0.0", "bool", False),
        TagSpec("sayi1", "sayı1 (IN1)", "%MW100", "int", 10, -1000, 1000),
        TagSpec("sayi2", "sayı2 (IN2)", "%MW102", "int", 3, -1000, 1000),
    ]
    outputs = [
        TagSpec("islem_yapildi", "işlem_yapıldı (ENO)", "%Q0.0", "bool", False),
        TagSpec("out_add", "ADD (IN1+IN2)", "%MW104", "int", 0),
        TagSpec("out_sub", "SUB (IN1-IN2)", "%MW106", "int", 0),
        TagSpec("out_mul", "MUL (IN1*IN2)", "%MW108", "int", 0),
        TagSpec("out_div", "DIV (IN1/IN2)", "%MW110", "int", 0),
        TagSpec("out_mod", "MOD (IN1%IN2)", "%MW112", "int", 0),
    ]

    def _step(self, dt_ms: int) -> None:
        if not self.hesapla:
            self.islem_yapildi = False
            return
        self.out_add = self.sayi1 + self.sayi2
        self.out_sub = self.sayi1 - self.sayi2
        self.out_mul = self.sayi1 * self.sayi2
        if self.sayi2 != 0:
            self.out_div = int(self.sayi1 / self.sayi2)
            self.out_mod = self.sayi1 - self.out_div * self.sayi2
            self.islem_yapildi = True
        else:
            self.islem_yapildi = False

    def test(self) -> None:
        self.reset()
        self.sayi1, self.sayi2, self.hesapla = 5, 3, True
        self.scan(100)
        assert self.out_add == 8 and self.out_sub == 2 and self.islem_yapildi is True
        self.sayi1, self.sayi2 = 10, 2; self.scan(100)
        assert self.out_mul == 20 and self.out_div == 5
        self.sayi1, self.sayi2 = 7, 2; self.scan(100)
        assert self.out_mod == 1
        self.sayi2 = 0; self.scan(100)
        assert self.islem_yapildi is False


class Ch09Fn02IsaretSaymaMinMax(SimBase):
    chapter = "9. Matematik Fonksiyonları"
    code = "9.F2"
    title = "ABS, NEG, INC, DEC, MIN ve MAX"
    pages = "s. 247-258"
    description = "Mutlak değer (ABS), tersleme (NEG), kenar tetikli artırma/azaltma (INC/DEC) ile MIN ve MAX fonksiyonları."
    inputs = [
        TagSpec("hesapla", "hesapla (EN)", "%I0.0", "bool", False),
        TagSpec("arttir", "arttır (INC |P|)", "%I0.1", "bool", False),
        TagSpec("azalt", "azalt (DEC |P|)", "%I0.2", "bool", False),
        TagSpec("in_real", "ABS Girişi", "%MD500", "float", -15.6, -100.0, 100.0),
        TagSpec("in_neg", "NEG Girişi", "%MW100", "int", -5, -100, 100),
        TagSpec("v1", "MIN/MAX IN1", "%MD504", "float", 3.7, -100.0, 100.0),
        TagSpec("v2", "MIN/MAX IN2", "%MD508", "float", -18.4, -100.0, 100.0),
        TagSpec("v3", "MIN/MAX IN3", "%MD512", "float", 52.1, -100.0, 100.0),
    ]
    outputs = [
        TagSpec("out_abs", "ABS Sonuç", "%MD520", "float", 0.0),
        TagSpec("out_neg", "NEG Sonuç", "%MW102", "int", 0),
        TagSpec("inc_dec_val", "INC/DEC Değeri", "%MW104", "int", 20),
        TagSpec("out_min", "MIN Sonuç", "%MD524", "float", 0.0),
        TagSpec("out_max", "MAX Sonuç", "%MD528", "float", 0.0),
    ]

    def _init_blocks(self) -> None:
        self.p_inc = P_EDGE()
        self.p_dec = P_EDGE()

    def _step(self, dt_ms: int) -> None:
        if self.p_inc(self.arttir):
            self.inc_dec_val += 1
        if self.p_dec(self.azalt):
            self.inc_dec_val -= 1
        if self.hesapla:
            self.out_abs = abs(self.in_real)
            self.out_neg = -self.in_neg
            self.out_min = min(self.v1, self.v2, self.v3)
            self.out_max = max(self.v1, self.v2, self.v3)

    def test(self) -> None:
        self.reset()
        self.hesapla = True; self.scan(100)
        assert math.isclose(self.out_abs, 15.6) and self.out_neg == 5
        assert math.isclose(self.out_min, -18.4) and math.isclose(self.out_max, 52.1)
        self.arttir = True; self.scan(100); self.scan(100)  # Basılı tutma tek kez artırır
        assert self.inc_dec_val == 21
        self.arttir = False; self.scan(100)
        self.azalt = True; self.scan(100)
        assert self.inc_dec_val == 20


class Ch09Fn03UsKokLogKesir(SimBase):
    chapter = "9. Matematik Fonksiyonları"
    code = "9.F3"
    title = "SQR, SQRT, LN, EXP, FRAC ve EXPT"
    pages = "s. 259-266, 283-286"
    description = "Kare, karekök, doğal logaritma (LN), üstel (EXP), kesirli kısım (FRAC) ve üs alma (EXPT) fonksiyonları."
    inputs = [
        TagSpec("hesapla", "hesapla (EN)", "%I0.0", "bool", False),
        TagSpec("in1", "IN1 (Sayı)", "%MD100", "float", 16.0, -100.0, 100.0),
        TagSpec("in2", "IN2 (EXPT Üs)", "%MD104", "float", 1.2, -10.0, 10.0),
    ]
    outputs = [
        TagSpec("eno", "işlem_yapıldı (ENO)", "%Q0.0", "bool", False),
        TagSpec("out_sqr", "SQR(IN1)", "SQR", "float", 0.0),
        TagSpec("out_sqrt", "SQRT(IN1)", "SQRT", "float", 0.0),
        TagSpec("out_ln", "LN(IN1)", "LN", "float", 0.0),
        TagSpec("out_exp", "EXP(IN1)", "EXP", "float", 0.0),
        TagSpec("out_frac", "FRAC(IN1)", "FRAC", "float", 0.0),
        TagSpec("out_expt", "EXPT(IN1,IN2)", "EXPT", "float", 0.0),
    ]

    def _step(self, dt_ms: int) -> None:
        if not self.hesapla:
            self.eno = False
            return
        x = self.in1
        ok = True
        self.out_sqr = x * x
        self.out_frac = x - math.trunc(x)
        if x >= 0:
            self.out_sqrt = math.sqrt(x)
        else:
            ok = False
        if x > 0:
            self.out_ln = math.log(x)
            self.out_expt = x ** self.in2
        else:
            ok = False
        try:
            self.out_exp = math.exp(x)
        except OverflowError:
            ok = False
        self.eno = ok

    def test(self) -> None:
        self.reset()
        self.hesapla = True
        self.in1 = 12.0; self.scan(100); assert math.isclose(self.out_sqr, 144.0)
        self.in1 = 16.0; self.scan(100); assert math.isclose(self.out_sqrt, 4.0)
        self.in1 = 70.0; self.scan(100); assert math.isclose(self.out_ln, 4.248495, rel_tol=1e-5)
        self.in1 = 10.0; self.scan(100); assert math.isclose(self.out_exp, 22026.4658, rel_tol=1e-4)
        self.in1 = 18.48673; self.scan(100); assert math.isclose(self.out_frac, 0.48673, abs_tol=1e-5)
        self.in1, self.in2 = 7.4, 1.2; self.scan(100); assert math.isclose(self.out_expt, 11.04277, rel_tol=1e-4)
        self.in1 = -1.0; self.scan(100); assert self.eno is False


class Ch09Fn04Trigonometrik(SimBase):
    chapter = "9. Matematik Fonksiyonları"
    code = "9.F4"
    title = "SIN, COS, TAN, ASIN, ACOS ve ATAN"
    pages = "s. 271-282"
    description = "Radyan cinsinden trigonometrik ve ters trigonometrik fonksiyonlar."
    inputs = [
        TagSpec("hesapla", "hesapla (EN)", "%I0.0", "bool", False),
        TagSpec("aci", "Açı / Değer (Rad)", "%MD100", "float", 2.8, -10.0, 10.0),
    ]
    outputs = [
        TagSpec("eno", "işlem_yapıldı (ENO)", "%Q0.0", "bool", False),
        TagSpec("o_sin", "SIN", "SIN", "float", 0.0),
        TagSpec("o_cos", "COS", "COS", "float", 0.0),
        TagSpec("o_tan", "TAN", "TAN", "float", 0.0),
        TagSpec("o_asin", "ASIN ([-1,1])", "ASIN", "float", 0.0),
        TagSpec("o_acos", "ACOS ([-1,1])", "ACOS", "float", 0.0),
        TagSpec("o_atan", "ATAN", "ATAN", "float", 0.0),
    ]

    def _step(self, dt_ms: int) -> None:
        if not self.hesapla:
            self.eno = False
            return
        x = self.aci
        self.o_sin = math.sin(x)
        self.o_cos = math.cos(x)
        self.o_tan = math.tan(x)
        self.o_atan = math.atan(x)
        if -1.0 <= x <= 1.0:
            self.o_asin = math.asin(x)
            self.o_acos = math.acos(x)
        self.eno = True

    def test(self) -> None:
        self.reset()
        self.hesapla = True
        self.aci = 2.8; self.scan(100)
        assert math.isclose(self.o_sin, 0.3349882, abs_tol=1e-5)
        assert math.isclose(self.o_cos, -0.9422223, abs_tol=1e-5)
        assert math.isclose(self.o_tan, -0.3555299, abs_tol=1e-5)
        self.aci = -0.5; self.scan(100)
        assert math.isclose(self.o_asin, -0.5235988, abs_tol=1e-5)
        assert math.isclose(self.o_acos, 2.094395, abs_tol=1e-5)
        self.aci = 5.0; self.scan(100)
        assert math.isclose(self.o_atan, 1.373401, abs_tol=1e-5)


class Ch09Fn05Calculate(SimBase):
    chapter = "9. Matematik Fonksiyonları"
    code = "9.F5"
    title = "CALCULATE Bloğu: (IN1 + IN2) * IN3"
    pages = "s. 295-296"
    description = "hesapla (%I0.0) basılıyken OUT := (IN1 + IN2) * IN3 ifadesini hesaplar."
    inputs = [
        TagSpec("hesapla", "hesapla (EN)", "%I0.0", "bool", False),
        TagSpec("in1", "sayı1 (IN1)", "%MD100", "float", 6.0, -100.0, 100.0),
        TagSpec("in2", "sayı2 (IN2)", "%MD108", "float", 9.0, -100.0, 100.0),
        TagSpec("in3", "sayı3 (IN3)", "%MD112", "float", 2.0, -100.0, 100.0),
    ]
    outputs = [
        TagSpec("islem", "işlem_yapıldı", "%Q0.0", "bool", False),
        TagSpec("sonuc", "sonuç", "%MD116", "float", 0.0),
    ]

    def _step(self, dt_ms: int) -> None:
        self.islem = self.hesapla
        if self.hesapla:
            self.sonuc = (self.in1 + self.in2) * self.in3

    def test(self) -> None:
        self.reset()
        self.scan(100); assert self.sonuc == 0.0
        self.hesapla = True; self.scan(100)
        assert math.isclose(self.sonuc, 30.0) and self.islem is True


class Ch09Ex01PistonHizi(SimBase):
    chapter = "9. Matematik Fonksiyonları"
    code = "9.Ö1"
    title = "Örnek 1: Pnömatik Piston Hızı (mm/s)"
    pages = "s. 243-244"
    description = "100 mm boyundaki silindirin içeriden ayrıldığı andan (piston_içeride düşen kenar) dışarı ulaştığı ana (piston_dışarıda yükselen kenar) kadar geçen süreden hız = 100000 / ET_ms (mm/s) hesaplanır."
    inputs = [
        TagSpec("disari_buton", "dışarı_buton", "%I0.0", "bool", False),
        TagSpec("iceri_buton", "içeri_buton", "%I0.1", "bool", False),
        TagSpec("piston_iceride", "piston_içeride", "%I0.2", "bool", True),
        TagSpec("piston_disarida", "piston_dışarıda", "%I0.3", "bool", False),
    ]
    outputs = [
        TagSpec("disari_role", "dışarı_röle", "%Q0.0", "bool", False),
        TagSpec("iceri_role", "içeri_röle", "%Q0.1", "bool", False, color="blue"),
        TagSpec("hiz", "Hız (mm/s)", "%MD100", "int", 0),
    ]
    internals = [TagSpec("zaman_et", "Zaman.ET (ms)", "%DB1.ET", "int", 0)]

    def _init_blocks(self) -> None:
        self.n_ic = N_EDGE(True)
        self.p_dis = P_EDGE(False)
        self.tp = TP(1000000)

    def _step(self, dt_ms: int) -> None:
        self.disari_role = self.disari_buton
        self.iceri_role = self.iceri_buton
        self.tp(self.n_ic(self.piston_iceride), dt_ms)
        self.zaman_et = self.tp.et_ms
        if self.p_dis(self.piston_disarida) and self.tp.et_ms > 0:
            self.hiz = int(100000 // self.tp.et_ms)

    def test(self) -> None:
        self.reset()
        self.disari_buton = True; self.piston_iceride = False
        self.run_ms(400, 100)
        self.piston_disarida = True; self.scan(100)  # toplam 500ms
        assert self.hiz == 200 and self.disari_role is True


class Ch09Ex02UsluSayi(SimBase):
    chapter = "9. Matematik Fonksiyonları"
    code = "9.Ö2"
    title = "Örnek 2: Üslü Sayı (a^b = e^(b*ln(a)))"
    pages = "s. 267-268"
    description = "Tabanı bilinen a^b üslü sayısını LN -> MUL -> EXP bloklarıyla hesaplar (varsayılan 4^5 = 1024)."
    inputs = [
        TagSpec("a", "Taban (a)", "IN_a", "float", 4.0, 0.01, 100.0),
        TagSpec("b", "Üs (b)", "IN_b", "float", 5.0, -10.0, 20.0),
    ]
    outputs = [TagSpec("sonuc", "Sonuç (a^b)", "%MD8", "float", 0.0)]
    internals = [
        TagSpec("tag1", "Tag_1 = ln(a)", "%MD0", "float", 0.0),
        TagSpec("tag2", "Tag_2 = b*ln(a)", "%MD4", "float", 0.0),
    ]

    def _step(self, dt_ms: int) -> None:
        if self.a > 0:
            self.tag1 = math.log(self.a)
            self.tag2 = self.tag1 * self.b
            self.sonuc = math.exp(self.tag2)

    def test(self) -> None:
        self.reset()
        self.scan(100); assert math.isclose(self.sonuc, 1024.0, rel_tol=1e-5)
        self.a, self.b = 2.0, 8.0; self.scan(100)
        assert math.isclose(self.sonuc, 256.0, rel_tol=1e-5)


class Ch09Ex03Log10(SimBase):
    chapter = "9. Matematik Fonksiyonları"
    code = "9.Ö3"
    title = "Örnek 3: 10 Tabanında Logaritma (log10)"
    pages = "s. 269-270"
    description = "log10(a) = ln(a) / ln(10) bağıntısı ile 10 tabanlı logaritma hesaplar (varsayılan log10(1000) = 3)."
    inputs = [TagSpec("a", "Sayı (a)", "IN_a", "float", 1000.0, 0.001, 1000000.0)]
    outputs = [TagSpec("sonuc", "log10(a)", "%MD8", "float", 0.0)]
    internals = [
        TagSpec("tag1", "ln(10)", "%MD0", "float", 0.0),
        TagSpec("tag2", "ln(a)", "%MD4", "float", 0.0),
    ]

    def _step(self, dt_ms: int) -> None:
        if self.a > 0:
            self.tag1 = math.log(10.0)
            self.tag2 = math.log(self.a)
            self.sonuc = self.tag2 / self.tag1

    def test(self) -> None:
        self.reset()
        self.scan(100); assert math.isclose(self.sonuc, 3.0, rel_tol=1e-5)
        self.a = 100.0; self.scan(100); assert math.isclose(self.sonuc, 2.0, rel_tol=1e-5)


class Ch09Ex04Hipotenus(SimBase):
    chapter = "9. Matematik Fonksiyonları"
    code = "9.Ö4"
    title = "Örnek 4: Dik Üçgen Hipotenüs"
    pages = "s. 287-289"
    description = "kenar1 (%MD100) ve kenar2 (%MD104) değerlerinden SQR -> ADD -> SQRT ile hipotenüs (%MD120) hesaplar."
    inputs = [
        TagSpec("kenar1", "kenar1", "%MD100", "float", 3.0, 0.0, 1000.0),
        TagSpec("kenar2", "kenar2", "%MD104", "float", 4.0, 0.0, 1000.0),
    ]
    outputs = [TagSpec("hipotenus", "hipotenüs", "%MD120", "float", 0.0)]
    internals = [
        TagSpec("k1_kare", "kenar1_kare", "%MD108", "float", 0.0),
        TagSpec("k2_kare", "kenar2_kare", "%MD112", "float", 0.0),
        TagSpec("toplam", "kareler_toplamı", "%MD116", "float", 0.0),
    ]

    def _step(self, dt_ms: int) -> None:
        self.k1_kare = self.kenar1 ** 2
        self.k2_kare = self.kenar2 ** 2
        self.toplam = self.k1_kare + self.k2_kare
        self.hipotenus = math.sqrt(self.toplam)

    def test(self) -> None:
        self.reset()
        self.scan(100); assert math.isclose(self.hipotenus, 5.0)
        self.kenar1, self.kenar2 = 5.0, 12.0; self.scan(100)
        assert math.isclose(self.hipotenus, 13.0)


class Ch09Ex05TamFonksiyonluSayici(SimBase):
    chapter = "9. Matematik Fonksiyonları"
    code = "9.Ö5"
    title = "Örnek 5: Tam Fonksiyonlu Sayıcı (+10 / -5)"
    pages = "s. 290-291"
    description = "ileri_say (%I0.0) +10 artırır, geri_say (%I0.1) -5 azaltır, reset (%I0.2) sıfırlar, set (%I0.3) set_değeri (%MD100) atar. sayıcı >= 100 ise çıkış (%Q0.0) aktif olur."
    inputs = [
        TagSpec("ileri_say", "ileri_say (+10)", "%I0.0", "bool", False),
        TagSpec("geri_say", "geri_say (-5)", "%I0.1", "bool", False),
        TagSpec("reset_btn", "reset_butonu", "%I0.2", "bool", False),
        TagSpec("set_btn", "set_butonu", "%I0.3", "bool", False),
        TagSpec("set_degeri", "set_değeri", "%MD100", "float", 90.0, -1000.0, 1000.0),
    ]
    outputs = [
        TagSpec("cikis", "çıkış (>=100)", "%Q0.0", "bool", False),
        TagSpec("sayici", "sayıcı", "%MD104", "float", 0.0),
    ]

    def _init_blocks(self) -> None:
        self.p_ileri = P_EDGE()
        self.p_geri = P_EDGE()

    def _step(self, dt_ms: int) -> None:
        if self.reset_btn:
            self.sayici = 0.0
        if self.set_btn:
            self.sayici = self.set_degeri
        if self.p_ileri(self.ileri_say):
            self.sayici += 10.0
        if self.p_geri(self.geri_say):
            self.sayici -= 5.0
        self.cikis = self.sayici >= 100.0

    def test(self) -> None:
        self.reset()
        self.set_degeri = 90.0; self.set_btn = True; self.scan(100); self.set_btn = False
        assert self.sayici == 90.0 and self.cikis is False
        self.ileri_say = True; self.scan(100); self.ileri_say = False
        assert self.sayici == 100.0 and self.cikis is True
        self.geri_say = True; self.scan(100); self.geri_say = False
        assert self.sayici == 95.0 and self.cikis is False
        self.reset_btn = True; self.scan(100)
        assert self.sayici == 0.0


class Ch09Ex06TekFazliMotorGuc(SimBase):
    chapter = "9. Matematik Fonksiyonları"
    code = "9.Ö6"
    title = "Örnek 6: Tek Fazlı Motor Güç (P, Q, S)"
    pages = "s. 292-294"
    description = "U=220V, I=10A, cos(φ)=0.75 değerleriyle Görünür (S), Aktif (P) ve Reaktif (Q) güçleri hesaplar."
    inputs = [
        TagSpec("gerilim", "gerilim (V)", "%MD112", "float", 220.0, 0.0, 500.0),
        TagSpec("akim", "akım (A)", "%MD108", "float", 10.0, 0.0, 100.0),
        TagSpec("guc_faktoru", "güç_faktörü (cos φ)", "%MD104", "float", 0.75, 0.0, 1.0),
    ]
    outputs = [
        TagSpec("gorunur_guc", "Görünür Güç S (VA)", "%MD124", "float", 0.0),
        TagSpec("aktif_guc", "Aktif Güç P (W)", "%MD116", "float", 0.0),
        TagSpec("reaktif_guc", "Reaktif Güç Q (VAr)", "%MD120", "float", 0.0),
    ]
    internals = [
        TagSpec("faz_acisi", "faz_açısı (rad)", "%MD100", "float", 0.0),
        TagSpec("sinus_fi", "sinüs_fi", "%MD128", "float", 0.0),
    ]

    def _step(self, dt_ms: int) -> None:
        pf = max(-1.0, min(1.0, self.guc_faktoru))
        self.gorunur_guc = self.gerilim * self.akim
        self.aktif_guc = self.gerilim * self.akim * pf
        self.faz_acisi = math.acos(pf)
        self.sinus_fi = math.sin(self.faz_acisi)
        self.reaktif_guc = self.gerilim * self.akim * self.sinus_fi

    def test(self) -> None:
        self.reset()
        self.scan(100)
        assert math.isclose(self.gorunur_guc, 2200.0)
        assert math.isclose(self.aktif_guc, 1650.0)
        assert math.isclose(self.reaktif_guc, 1455.163, rel_tol=1e-4)


class Ch09Ex07SilindirKazanHacmi(SimBase):
    chapter = "9. Matematik Fonksiyonları"
    code = "9.Ö7"
    title = "Örnek 7: Silindir Kazan Hacmi (V = πr²h)"
    pages = "s. 297-298"
    description = "CALCULATE bloğu (3.1415927 * SQR(yarıçap) * yükseklik) ile silindirik kazan hacmini hesaplar."
    inputs = [
        TagSpec("yaricap", "yarıçap (m)", "%MD100", "float", 3.0, 0.0, 50.0),
        TagSpec("yukseklik", "yükseklik (m)", "%MD104", "float", 10.0, 0.0, 100.0),
    ]
    outputs = [TagSpec("hacim", "Hacim (m³)", "%MD108", "float", 0.0)]

    def _step(self, dt_ms: int) -> None:
        self.hacim = 3.1415927 * (self.yaricap ** 2) * self.yukseklik

    def test(self) -> None:
        self.reset()
        self.scan(100)
        assert math.isclose(self.hacim, 282.743343, rel_tol=1e-5)


# =============================================================================
# 7. BÖLÜM 10 — VERİ TİPLERİ DÖNÜŞÜMÜ (2 Fonksiyon + 1 Örnek = 3 Simülasyon)
# =============================================================================

class Ch10Fn01ConvYuvarlama(SimBase):
    chapter = "10. Veri Tiplerinin Dönüştürülmesi"
    code = "10.F1"
    title = "CONV, ROUND, CEIL, FLOOR ve TRUNC"
    pages = "s. 299-308"
    description = "dönüştür (%I0.0) aktifken Int->Real dönüşümü (CONV) ve Real->DInt yuvarlama/kesme fonksiyonlarını gösterir."
    inputs = [
        TagSpec("donustur", "dönüştür (EN)", "%I0.0", "bool", False),
        TagSpec("in_int", "CONV Giriş (Int)", "%MW100", "int", 15, -1000, 1000),
        TagSpec("in_real", "Yuvarlama Giriş (Real)", "%MD100", "float", 21.5, -100.0, 100.0),
    ]
    outputs = [
        TagSpec("islem", "işlem_yapıldı", "%Q0.0", "bool", False),
        TagSpec("out_conv", "CONV (Int->Real)", "CONV", "float", 0.0),
        TagSpec("out_round", "ROUND (Çifte Yuvarla)", "ROUND", "int", 0),
        TagSpec("out_ceil", "CEIL (Yukarı)", "CEIL", "int", 0),
        TagSpec("out_floor", "FLOOR (Aşağı)", "FLOOR", "int", 0),
        TagSpec("out_trunc", "TRUNC (Kesme)", "TRUNC", "int", 0),
    ]

    def _step(self, dt_ms: int) -> None:
        self.islem = self.donustur
        if self.donustur:
            self.out_conv = float(self.in_int)
            self.out_round = int(round(self.in_real))
            self.out_ceil = int(math.ceil(self.in_real))
            self.out_floor = int(math.floor(self.in_real))
            self.out_trunc = int(math.trunc(self.in_real))

    def test(self) -> None:
        self.reset()
        self.donustur = True
        self.in_int = 15; self.in_real = 21.5; self.scan(100)
        assert self.out_conv == 15.0 and self.out_round == 22
        self.in_real = 8.1; self.scan(100); assert self.out_ceil == 9
        self.in_real = -5.3; self.scan(100); assert self.out_floor == -6 and self.out_trunc == -5


class Ch10Fn02ScaleNorm(SimBase):
    chapter = "10. Veri Tiplerinin Dönüştürülmesi"
    code = "10.F2"
    title = "SCALE_X ve NORM_X Fonksiyonları"
    pages = "s. 309-312"
    description = "NORM_X değerleri [0.0..1.0] aralığına normalleştirir; SCALE_X [MIN..MAX] aralığına ölçekler."
    inputs = [
        TagSpec("donustur", "dönüştür (EN)", "%I0.0", "bool", False),
        TagSpec("alt_sinir", "alt_sınır (MIN)", "%MW102", "int", 0, -100, 100),
        TagSpec("ust_sinir", "üst_sınır (MAX)", "%MW100", "int", 100, 1, 1000),
        TagSpec("norm_val", "NORM_X VALUE (Int)", "%MW200", "int", 50, 0, 200),
        TagSpec("scale_val", "SCALE_X VALUE (Real)", "%MD200", "float", 0.15, 0.0, 10.0),
    ]
    outputs = [
        TagSpec("islem", "işlem_yapıldı", "%Q0.0", "bool", False),
        TagSpec("out_norm", "NORM_X Çıkış (Real)", "%MD300", "float", 0.0),
        TagSpec("out_scale", "SCALE_X Çıkış (Int)", "%MW300", "int", 0),
    ]

    def _step(self, dt_ms: int) -> None:
        self.islem = self.donustur
        if self.donustur and self.ust_sinir != self.alt_sinir:
            self.out_norm = norm_x(self.alt_sinir, self.norm_val, self.ust_sinir)
            self.out_scale = scale_x(self.alt_sinir, self.scale_val, self.ust_sinir, as_int=True)

    def test(self) -> None:
        self.reset()
        self.donustur = True; self.scan(100)
        assert math.isclose(self.out_norm, 0.5) and self.out_scale == 15
        self.alt_sinir, self.ust_sinir, self.scale_val = 10, 90, 8.53; self.scan(100)
        assert self.out_scale == 692


class Ch10Ex01KazanSicakligi(SimBase):
    chapter = "10. Veri Tiplerinin Dönüştürülmesi"
    code = "10.Ö1"
    title = "Örnek 1: Kazan Sıcaklığı (0–500 °C)"
    pages = "s. 313-314"
    description = "Analog giriş IW64 (0..27648) NORM_X -> SCALE_X zinciriyle 0.0..500.0 °C sıcaklığa dönüştürülür."
    inputs = [TagSpec("sensor", "sensör (0..27648)", "%IW64", "int", 13824, 0, 27648)]
    outputs = [TagSpec("sicaklik", "Sıcaklık (°C)", "%MD100", "float", 0.0)]
    internals = [TagSpec("tag1", "NORM_X (0..1)", "%MD0", "float", 0.0)]

    def _step(self, dt_ms: int) -> None:
        self.tag1 = norm_x(0, self.sensor, 27648)
        self.sicaklik = scale_x(0.0, self.tag1, 500.0, as_int=False)

    def test(self) -> None:
        self.reset()
        for raw, exp in ((0, 0.0), (13824, 250.0), (27648, 500.0)):
            self.sensor = raw; self.scan(100)
            assert math.isclose(self.sicaklik, exp, abs_tol=1e-4)


# =============================================================================
# 8. BÖLÜM 11 — ANALOG DEĞERLERİN İŞLENMESİ (4 Örnek)
# =============================================================================

class Ch11Ex01AnalogGirisCikis(SimBase):
    chapter = "11. Analog Değerlerin İşlenmesi"
    code = "11.Ö1"
    title = "Örnek 1: Analog Giriş Okuma ve Çıkış Yazma"
    pages = "s. 321-322"
    description = "IW64 analog girişi MW0 belleğine, MW2 sayısal değeri QW80 analog çıkışına taşınır (0..27648 <-> 0..10V)."
    inputs = [
        TagSpec("analog_giris", "analog_giriş_1", "%IW64", "int", 5529, 0, 27648),
        TagSpec("verilen_deger", "verilen_sayısal_değer", "%MW2", "int", 5529, 0, 27648),
    ]
    outputs = [
        TagSpec("okunan_deger", "okunan_sayısal_değer", "%MW0", "int", 0),
        TagSpec("analog_cikis", "analog_çıkış", "%QW80", "int", 0),
        TagSpec("cikis_volt", "Çıkış Gerilimi (V)", "V_OUT", "float", 0.0),
    ]

    def _step(self, dt_ms: int) -> None:
        self.okunan_deger = self.analog_giris
        self.analog_cikis = self.verilen_deger
        self.cikis_volt = round((self.analog_cikis / 27648.0) * 10.0, 3)

    def test(self) -> None:
        self.reset()
        self.scan(100)
        assert self.okunan_deger == 5529 and self.analog_cikis == 5529
        assert math.isclose(self.cikis_volt, 2.0, abs_tol=0.01)


class Ch11Ex02UcgenDalga(SimBase):
    chapter = "11. Analog Değerlerin İşlenmesi"
    code = "11.Ö2"
    title = "Örnek 2: 0–10V Üçgen Dalga Üreteci (10 Hz)"
    pages = "s. 323-325"
    description = "10 Hz (TON 100ms) saatle CTUD 0->100->0 sayar; QW80 çıkışında 0..27648 (0..10V) üçgen dalga oluşur. (PDF s.324 PV=101 -> 100 düzeltildi.)"
    inputs = [
        TagSpec("basla", "başla", "%I0.0", "bool", False),
        TagSpec("dur", "dur", "%I0.1", "bool", False),
    ]
    outputs = [
        TagSpec("analog_cikis", "analog_çıkış (0..27648)", "%QW80", "int", 0),
        TagSpec("volt", "Çıkış Gerilimi (V)", "V_OUT", "float", 0.0),
        TagSpec("scale_x_out", "Alternatif SCALE_X", "QW80_SX", "int", 0),
    ]
    internals = [
        TagSpec("calisiyor", "sistem_çalışıyor", "%M0.0", "bool", False),
        TagSpec("sayma_tamam", "sayma_tamam (İniş)", "%M0.1", "bool", False),
        TagSpec("sayici_icerigi", "sayıcı_içeriği (0..100)", "%MW10", "int", 0),
    ]

    def _init_blocks(self) -> None:
        self.sr = SR()
        self.z1 = TON(100)
        self.ctud = CTUD(100)

    def _step(self, dt_ms: int) -> None:
        self.calisiyor = self.sr(self.basla, self.dur)
        self.z1(self.calisiyor and (not self.z1.q), dt_ms)
        clk_10hz = self.calisiyor and (self.z1.et_ms >= 50)
        cu = self.calisiyor and (not self.sayma_tamam) and clk_10hz
        cd = self.calisiyor and self.sayma_tamam and clk_10hz
        qu, qd = self.ctud(cu, cd, self.dur, False)
        if self.dur:
            self.sayma_tamam = False
        elif qu:
            self.sayma_tamam = True
        elif qd:
            self.sayma_tamam = False
        self.sayici_icerigi = self.ctud.cv
        self.analog_cikis = int(round(float(self.sayici_icerigi) * 276.48))
        self.scale_x_out = int(round(float(self.sayici_icerigi) * 276.0))
        self.volt = round((self.analog_cikis / 27648.0) * 10.0, 2)

    def test(self) -> None:
        self.reset()
        self.basla = True; self.scan(50); self.basla = False
        peak = False
        back_zero = False
        for _ in range(2000):
            self.scan(25)
            if self.sayici_icerigi == 100:
                peak = True
                assert self.analog_cikis == 27648
            if peak and self.sayici_icerigi == 0:
                back_zero = True
                assert self.analog_cikis == 0
                break
        assert peak and back_zero
        self.dur = True; self.scan(25)
        assert self.calisiyor is False and self.sayici_icerigi == 0


class Ch11Ex03TankDoluluk(SimBase):
    chapter = "11. Analog Değerlerin İşlenmesi"
    code = "11.Ö3"
    title = "Örnek 3: Tank Doluluk İzleme (%20 / Normal / %80)"
    pages = "s. 326-328"
    description = "IW64 (0..27648): >=22118 (%80) yüksek, <=5530 (%20) düşük, arası normal lambasını yakar."
    inputs = [TagSpec("seviye", "seviye_sensörü (0..27648)", "%IW64", "int", 13824, 0, 27648)]
    outputs = [
        TagSpec("yuksek", "seviye_yüksek (>=%80)", "%Q0.0", "bool", False, color="red"),
        TagSpec("dusuk", "seviye_düşük (<=%20)", "%Q0.1", "bool", False, color="amber"),
        TagSpec("normal", "seviye_normal", "%Q0.2", "bool", True, color="green"),
    ]
    internals = [TagSpec("yuzde", "Doluluk (%)", "%", "float", 50.0)]

    def _step(self, dt_ms: int) -> None:
        self.yuksek = self.seviye >= 22118
        self.dusuk = self.seviye <= 5530
        self.normal = (not self.yuksek) and (not self.dusuk)
        self.yuzde = round((self.seviye / 27648.0) * 100.0, 1)

    def test(self) -> None:
        self.reset()
        self.seviye = 5530; self.scan(100); assert self.dusuk and not self.normal
        self.seviye = 13824; self.scan(100); assert self.normal and not self.yuksek and not self.dusuk
        self.seviye = 22118; self.scan(100); assert self.yuksek and not self.normal


class Ch11Ex04SuSicakligi(SimBase):
    chapter = "11. Analog Değerlerin İşlenmesi"
    code = "11.Ö4"
    title = "Örnek 4: Kazan Su Sıcaklığı (0–100 °C, 3 Yöntem)"
    pages = "s. 329-332"
    description = "IW64 (0..27648) analog değerini 0..100 °C tam sayı sıcaklığa 3 yöntemle dönüştürür (CONV/DIV, NORM_X/MUL, NORM_X/SCALE_X)."
    inputs = [TagSpec("sensor", "sıcaklık_sensörü", "%IW64", "int", 13832, 0, 27648)]
    outputs = [
        TagSpec("m1", "Yöntem 1 (DIV 276.48)", "%MW100(1)", "int", 0),
        TagSpec("m2", "Yöntem 2 (NORM_X*100)", "%MW100(2)", "int", 0),
        TagSpec("m3", "Yöntem 3 (SCALE_X)", "%MW100(3)", "int", 0),
    ]

    def _step(self, dt_ms: int) -> None:
        self.m1 = int(round(float(self.sensor) / 276.48))
        n = norm_x(0, self.sensor, 27648)
        self.m2 = int(round(n * 100.0))
        self.m3 = scale_x(0, n, 100, as_int=True)

    def test(self) -> None:
        self.reset()
        for raw, exp in ((0, 0), (13832, 50), (27648, 100)):
            self.sensor = raw; self.scan(100)
            assert self.m1 == exp and self.m2 == exp and self.m3 == exp


# =============================================================================
# 9. BÖLÜM 12 — PLC UYGULAMALARI (20 Örnek)
# =============================================================================

class Ch12Ex01DortAnahtar(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö1"
    title = "Örnek 1: 4 Anahtarlı Lamba (S1&S2 veya S3&S4)"
    pages = "s. 333-334"
    description = "Yalnızca (S1 ve S2) ya da yalnızca (S3 ve S4) birlikte basılıyken L (%Q0.0) yanar."
    inputs = [
        TagSpec("s1", "S1", "%I0.0", "bool", False),
        TagSpec("s2", "S2", "%I0.1", "bool", False),
        TagSpec("s3", "S3", "%I0.2", "bool", False),
        TagSpec("s4", "S4", "%I0.3", "bool", False),
    ]
    outputs = [TagSpec("l", "L (Lamba)", "%Q0.0", "bool", False)]

    def _step(self, dt_ms: int) -> None:
        self.l = (self.s1 and self.s2 and (not self.s3) and (not self.s4)) or (
            (not self.s1) and (not self.s2) and self.s3 and self.s4
        )

    def test(self) -> None:
        self.reset()
        for mask in range(16):
            self.s1, self.s2, self.s3, self.s4 = bool(mask & 1), bool(mask & 2), bool(mask & 4), bool(mask & 8)
            self.scan(100)
            assert self.l is (mask in (0b0011, 0b1100))


class Ch12Ex02UcgenPres(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö2"
    title = "Örnek 2: Üçgen Pres Tezgahı (Tam 2 Buton)"
    pages = "s. 335-336"
    description = "Üç butondan herhangi ikisine birlikte basıldığında pres (%Q0.0) çalışır; üçüne birlikte basılınca çalışmaz."
    inputs = [
        TagSpec("b1", "B1", "%I0.0", "bool", False),
        TagSpec("b2", "B2", "%I0.1", "bool", False),
        TagSpec("b3", "B3", "%I0.2", "bool", False),
    ]
    outputs = [TagSpec("p", "P (Pres)", "%Q0.0", "bool", False)]

    def _step(self, dt_ms: int) -> None:
        self.p = (
            (self.b1 and self.b2 and (not self.b3))
            or (self.b1 and (not self.b2) and self.b3)
            or ((not self.b1) and self.b2 and self.b3)
        )

    def test(self) -> None:
        self.reset()
        for m in range(8):
            self.b1, self.b2, self.b3 = bool(m & 1), bool(m & 2), bool(m & 4)
            self.scan(100)
            assert self.p is ((self.b1 + self.b2 + self.b3) == 2)


class Ch12Ex03HirsizAlarmi(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö3"
    title = "Örnek 3: Hırsız Alarm Sistemi"
    pages = "s. 337-338"
    description = "Açma-kapama (%I0.0) açıkken sensör1 (%I0.1) veya sensör2 (%I0.2) algılarsa alarm (%Q0.0) çalar."
    inputs = [
        TagSpec("acma_kapama", "açma_kapama", "%I0.0", "bool", False),
        TagSpec("sensor1", "sensör1", "%I0.1", "bool", False),
        TagSpec("sensor2", "sensör2", "%I0.2", "bool", False),
    ]
    outputs = [TagSpec("alarm", "Alarm", "%Q0.0", "bool", False, color="red")]

    def _step(self, dt_ms: int) -> None:
        self.alarm = self.acma_kapama and (self.sensor1 or self.sensor2)

    def test(self) -> None:
        self.reset()
        for m in range(8):
            self.acma_kapama, self.sensor1, self.sensor2 = bool(m & 1), bool(m & 2), bool(m & 4)
            self.scan(100)
            assert self.alarm is (self.acma_kapama and (self.sensor1 or self.sensor2))


class Ch12Ex04UcAnahtarAydinlatma(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö4"
    title = "Örnek 4: 3 Anahtarlı Oda Aydınlatması (XOR)"
    pages = "s. 339-340"
    description = "Üç anahtardan herhangi birinin durumu değiştiğinde lamba (%Q0.0) durum değiştirir (3 girişli XOR)."
    inputs = [
        TagSpec("s1", "S1", "%I0.0", "bool", False),
        TagSpec("s2", "S2", "%I0.1", "bool", False),
        TagSpec("s3", "S3", "%I0.2", "bool", False),
    ]
    outputs = [TagSpec("l", "L (Lamba)", "%Q0.0", "bool", False, color="amber")]

    def _step(self, dt_ms: int) -> None:
        self.l = (
            (self.s1 and (not self.s2) and (not self.s3))
            or ((not self.s1) and self.s2 and (not self.s3))
            or ((not self.s1) and (not self.s2) and self.s3)
            or (self.s1 and self.s2 and self.s3)
        )

    def test(self) -> None:
        self.reset()
        for m in range(8):
            self.s1, self.s2, self.s3 = bool(m & 1), bool(m & 2), bool(m & 4)
            self.scan(100)
            assert self.l is (((self.s1 + self.s2 + self.s3) % 2) == 1)


class Ch12Ex05UcPompaDortLamba(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö5"
    title = "Örnek 5: 3 Pompa 4 Lamba Durum İzleme"
    pages = "s. 341-342"
    description = "Çalışan pompa sayısına göre (0, 1, 2, 3) ilgili durum lambası (%Q0.0..%Q0.3) yanar."
    inputs = [
        TagSpec("sinyal1", "Pompa 1 (sinyal1)", "%I0.0", "bool", False),
        TagSpec("sinyal2", "Pompa 2 (sinyal2)", "%I0.1", "bool", False),
        TagSpec("sinyal3", "Pompa 3 (sinyal3)", "%I0.2", "bool", False),
    ]
    outputs = [
        TagSpec("lamba1", "Lamba1 (0 Pompa)", "%Q0.0", "bool", True, color="red"),
        TagSpec("lamba2", "Lamba2 (1 Pompa)", "%Q0.1", "bool", False, color="amber"),
        TagSpec("lamba3", "Lamba3 (2 Pompa)", "%Q0.2", "bool", False, color="blue"),
        TagSpec("lamba4", "Lamba4 (3 Pompa)", "%Q0.3", "bool", False, color="green"),
    ]

    def _step(self, dt_ms: int) -> None:
        a, b, c = self.sinyal1, self.sinyal2, self.sinyal3
        self.lamba1 = (not a) and (not b) and (not c)
        self.lamba2 = (a and (not b) and (not c)) or ((not a) and b and (not c)) or ((not a) and (not b) and c)
        self.lamba3 = (a and b and (not c)) or (a and (not b) and c) or ((not a) and b and c)
        self.lamba4 = a and b and c

    def test(self) -> None:
        self.reset()
        for m in range(8):
            self.sinyal1, self.sinyal2, self.sinyal3 = bool(m & 1), bool(m & 2), bool(m & 4)
            self.scan(100)
            cnt = self.sinyal1 + self.sinyal2 + self.sinyal3
            assert [self.lamba1, self.lamba2, self.lamba3, self.lamba4] == [cnt == k for k in range(4)]


class Ch12Ex06OtoparkHavalandirma(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö6"
    title = "Örnek 6: Kapalı Otopark 4 Havalandırma İzleme"
    pages = "s. 343-345"
    description = "0-1 cihaz -> kırmızı (%Q0.0), 2 cihaz -> sarı (%Q0.1), 3-4 cihaz -> yeşil (%Q0.2) yanar."
    inputs = [
        TagSpec("h1", "havalandırma1", "%I0.0", "bool", False),
        TagSpec("h2", "havalandırma2", "%I0.1", "bool", False),
        TagSpec("h3", "havalandırma3", "%I0.2", "bool", False),
        TagSpec("h4", "havalandırma4", "%I0.3", "bool", False),
    ]
    outputs = [
        TagSpec("kirmizi", "Kırmızı (0-1)", "%Q0.0", "bool", True, color="red"),
        TagSpec("sari", "Sarı (2)", "%Q0.1", "bool", False, color="amber"),
        TagSpec("yesil", "Yeşil (3-4)", "%Q0.2", "bool", False, color="green"),
    ]

    def _step(self, dt_ms: int) -> None:
        cnt = int(self.h1) + int(self.h2) + int(self.h3) + int(self.h4)
        self.kirmizi = cnt <= 1
        self.yesil = cnt >= 3
        self.sari = (not self.kirmizi) and (not self.yesil)

    def test(self) -> None:
        self.reset()
        for m in range(16):
            self.h1, self.h2, self.h3, self.h4 = bool(m & 1), bool(m & 2), bool(m & 4), bool(m & 8)
            self.scan(100)
            cnt = self.h1 + self.h2 + self.h3 + self.h4
            assert self.kirmizi is (cnt <= 1) and self.sari is (cnt == 2) and self.yesil is (cnt >= 3)


class Ch12Ex07KimyasalReaksiyon(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö7"
    title = "Örnek 7: Kimyasal Reaksiyon Kabı Kontrolü"
    pages = "s. 346-348"
    description = "Basınç ve sıcaklık sensörlerine göre emniyet valfi, soğuk su, ısıtıcı, karıştırıcı ve işletim durumu lambalarını yönetir."
    inputs = [
        TagSpec("by", "basınç_yüksek", "%I0.0", "bool", False),
        TagSpec("bd", "basınç_düşük", "%I0.1", "bool", False),
        TagSpec("sy", "sıcaklık_yüksek", "%I0.2", "bool", False),
        TagSpec("sd", "sıcaklık_düşük", "%I0.3", "bool", False),
    ]
    outputs = [
        TagSpec("karistirici", "karıştırıcı (KM)", "%Q0.0", "bool", False),
        TagSpec("emniyet", "emniyet_valfi (EV)", "%Q0.1", "bool", False, color="red"),
        TagSpec("soguk_su", "soğuk_su_girişi (SG)", "%Q0.2", "bool", False, color="blue"),
        TagSpec("isitici", "ısıtıcı (H)", "%Q0.3", "bool", False, color="amber"),
        TagSpec("baslangic", "başlangıç (Bş)", "%Q0.4", "bool", False, color="blue"),
        TagSpec("normal", "normal (Ni)", "%Q0.5", "bool", True, color="green"),
        TagSpec("alarm", "alarm (Al)", "%Q0.6", "bool", False, color="red"),
    ]

    def _step(self, dt_ms: int) -> None:
        self.emniyet = self.by
        self.soguk_su = self.sy
        self.isitici = self.sd or (self.bd and (not self.sy) and (not self.sd))
        self.karistirici = self.soguk_su or self.isitici
        self.baslangic = self.bd
        self.normal = (not self.by) and (not self.bd)
        self.alarm = self.by

    def test(self) -> None:
        self.reset()
        self.scan(100); assert self.normal and not self.karistirici
        self.bd = True; self.scan(100); assert self.baslangic and self.isitici and self.karistirici
        self.bd = False; self.by = True; self.sy = True; self.scan(100)
        assert self.alarm and self.emniyet and self.soguk_su and self.karistirici and not self.isitici


class Ch12Ex08UcBantliKonveyor(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö8"
    title = "Örnek 8: 3 Bantlı Konveyör Tertibatı"
    pages = "s. 349-351"
    description = "Kamyon (%I0.6) ve tüm termikler (%I0.3..%I0.5, NC: 1=Sağlam) tamamsa Bant3 çalışır; Bant3 çalışmadan Bant1/Bant2 çalışmaz; Bant1 ve Bant2 aynı anda çalışmaz."
    inputs = [
        TagSpec("b1_sw", "bant1_anahtarı", "%I0.0", "bool", False),
        TagSpec("b2_sw", "bant2_anahtarı", "%I0.1", "bool", False),
        TagSpec("b3_sw", "bant3_anahtarı", "%I0.2", "bool", False),
        TagSpec("t1", "bant1_termiği (NC)", "%I0.3", "bool", True, is_nc=True),
        TagSpec("t2", "bant2_termiği (NC)", "%I0.4", "bool", True, is_nc=True),
        TagSpec("t3", "bant3_termiği (NC)", "%I0.5", "bool", True, is_nc=True),
        TagSpec("kamyon", "kamyon_yerinde", "%I0.6", "bool", True),
    ]
    outputs = [
        TagSpec("b1_m", "bant1_motoru", "%Q0.0", "bool", False),
        TagSpec("b2_m", "bant2_motoru", "%Q0.1", "bool", False, color="blue"),
        TagSpec("b3_m", "bant3_motoru", "%Q0.2", "bool", False, color="amber"),
    ]

    def _step(self, dt_ms: int) -> None:
        # Not: Bant3 önce hesaplanarak 1 taramalık gecikme önlenir.
        self.b3_m = self.b3_sw and self.kamyon and self.t1 and self.t2 and self.t3
        self.b1_m = self.b1_sw and (not self.b2_m) and self.b3_m
        self.b2_m = self.b2_sw and (not self.b1_m) and self.b3_m

    def test(self) -> None:
        self.reset()
        self.b1_sw = True; self.scan(100); assert not self.b1_m and not self.b3_m
        self.b3_sw = True; self.scan(100); assert self.b3_m and self.b1_m and not self.b2_m
        self.b2_sw = True; self.scan(100); assert self.b1_m and not self.b2_m  # karşılıklı kilit
        self.t2 = False; self.scan(100); assert not self.b1_m and not self.b2_m and not self.b3_m


class Ch12Ex09MotorBaslatDurdur(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö9"
    title = "Örnek 9: Durdurma Öncelikli Motor (SR & Mühürleme)"
    pages = "s. 352-353"
    description = "Başlatma (%I0.0) ile çalışır, durdurma (%I0.1) ile durur; ikisine birlikte basılırsa motor çalışmaz. (a) SR, (b) Mühürleme."
    inputs = [
        TagSpec("baslatma", "başlatma", "%I0.0", "bool", False),
        TagSpec("durdurma", "durdurma", "%I0.1", "bool", False),
    ]
    outputs = [
        TagSpec("motor_a", "Motor (a: SR)", "%Q0.0(a)", "bool", False),
        TagSpec("motor_b", "Motor (b: Mühürleme)", "%Q0.0(b)", "bool", False, color="blue"),
    ]

    def _init_blocks(self) -> None:
        self.sr = SR()

    def _step(self, dt_ms: int) -> None:
        self.motor_a = self.sr(self.baslatma, self.durdurma)
        self.motor_b = (self.baslatma or self.motor_b) and (not self.durdurma)

    def test(self) -> None:
        self.reset()
        self.baslatma = True; self.scan(100); self.baslatma = False; self.scan(100)
        assert self.motor_a is True and self.motor_b is True
        self.baslatma = True; self.durdurma = True; self.scan(100)
        assert self.motor_a is False and self.motor_b is False


class Ch12Ex10DortTankGucSiniri(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö10"
    title = "Örnek 10: 4 Tank Pompası (Maks. 10 kW Sınırı)"
    pages = "s. 354-356"
    description = "P1=3kW, P2=2kW, P3=7kW, P4=5kW. Çift sensörler (S2,S4,S6,S8=boş) başlatır, tekler (S1,S3,S5,S7=dolu) durdurur. Toplam güç 10 kW'ı aşmaz."
    inputs = [
        TagSpec("s1", "S1 (Tank1 Dolu)", "%I0.0", "bool", False),
        TagSpec("s2", "S2 (Tank1 Boş)", "%I0.1", "bool", False),
        TagSpec("s3", "S3 (Tank2 Dolu)", "%I0.2", "bool", False),
        TagSpec("s4", "S4 (Tank2 Boş)", "%I0.3", "bool", False),
        TagSpec("s5", "S5 (Tank3 Dolu)", "%I0.4", "bool", False),
        TagSpec("s6", "S6 (Tank3 Boş)", "%I0.5", "bool", False),
        TagSpec("s7", "S7 (Tank4 Dolu)", "%I0.6", "bool", False),
        TagSpec("s8", "S8 (Tank4 Boş)", "%I0.7", "bool", False),
    ]
    outputs = [
        TagSpec("p1", "P1 (3 kW)", "%Q0.0", "bool", False),
        TagSpec("p2", "P2 (2 kW)", "%Q0.1", "bool", False),
        TagSpec("p3", "P3 (7 kW)", "%Q0.2", "bool", False, color="amber"),
        TagSpec("p4", "P4 (5 kW)", "%Q0.3", "bool", False, color="blue"),
        TagSpec("toplam_kw", "Toplam Güç (kW <= 10)", "kW", "int", 0),
    ]

    def _init_blocks(self) -> None:
        self.sr1, self.sr2, self.sr3, self.sr4 = SR(), SR(), SR(), SR()

    def _step(self, dt_ms: int) -> None:
        self.p1 = self.sr1(self.s2, self.s1 or (self.p2 and self.p3))
        self.p2 = self.sr2(self.s4, self.s3 or (self.p1 and self.p3))
        self.p3 = self.sr3(self.s6, self.s5 or (self.p1 and self.p2) or self.p4)
        self.p4 = self.sr4(self.s8, self.s7 or self.p3)
        self.toplam_kw = 3 * self.p1 + 2 * self.p2 + 7 * self.p3 + 5 * self.p4

    def test(self) -> None:
        self.reset()
        self.s2 = self.s4 = self.s8 = True; self.scan(100)
        assert self.p1 and self.p2 and self.p4 and self.toplam_kw == 10
        self.s6 = True; self.scan(100)
        assert not self.p3 and self.toplam_kw <= 10
        self.reset()
        self.s2 = self.s6 = True; self.scan(100)
        assert self.p1 and self.p3 and self.toplam_kw == 10
        self.s4 = self.s8 = True; self.scan(100)
        assert not self.p2 and not self.p4 and self.toplam_kw == 10
        self.s1 = True; self.s2 = False; self.scan(100)
        assert not self.p1 and self.p2 and self.p3 and not self.p4 and self.toplam_kw == 9
        self.reset()
        self.s6 = True; self.scan(100); assert self.p3 and self.toplam_kw == 7
        self.s8 = True; self.scan(100); assert not self.p4 and self.toplam_kw == 7
        self.s5 = True; self.s6 = False; self.scan(100)
        assert not self.p3 and self.p4 and self.toplam_kw == 5


class Ch12Ex11HidrolikPresCiftEtkili(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö11"
    title = "Örnek 11: Çift Etkili Hidrolik Pres (3s)"
    pages = "s. 357-358"
    description = "Start (%I0.0) ile piston aşağı iner (%Q0.1), aşağıda (%I0.2) 3s bekler, ardından yukarı çıkar (%Q0.0)."
    inputs = [
        TagSpec("start", "start", "%I0.0", "bool", False),
        TagSpec("yukarida", "piston_kolu_yukarıda", "%I0.1", "bool", True),
        TagSpec("asagida", "piston_kolu_aşağıda", "%I0.2", "bool", False),
    ]
    outputs = [
        TagSpec("yukariya", "piston_kolu_yukarıya", "%Q0.0", "bool", False, color="blue"),
        TagSpec("asagiya", "piston_kolu_aşağıya", "%Q0.1", "bool", False),
    ]
    internals = [TagSpec("bekleme_et", "Bekleme.ET (ms)", "%DB1.ET", "int", 0)]

    def _init_blocks(self) -> None:
        self.sr_asagi = SR()
        self.sr_yukari = SR()
        self.ton = TON(3000)

    def _step(self, dt_ms: int) -> None:
        self.ton(self.asagida, dt_ms)
        self.bekleme_et = self.ton.et_ms
        self.asagiya = self.sr_asagi(self.start and self.yukarida, self.ton.q)
        self.yukariya = self.sr_yukari(self.ton.q, self.yukarida)

    def test(self) -> None:
        self.reset()
        self.start = True; self.scan(100); self.start = False
        assert self.asagiya and not self.yukariya
        self.yukarida = False; self.asagida = True
        self.run_ms(3000, 100)
        assert not self.asagiya and self.yukariya
        self.asagida = False; self.yukarida = True; self.scan(100)
        assert not self.yukariya


class Ch12Ex12KaristirmaBesCevrim(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö12"
    title = "Örnek 12: Karıştırma Motoru (3s/2s × 5 Çevrim)"
    pages = "s. 359-360"
    description = "Açma-kapama (%I0.0) açıkken motor (%Q0.0) 3s çalışır 2s durur; 5. çalışmadan sonra veya anahtar kapanınca durur. (PDF s.360 Q0.1 & PV=6 aksaklığı Q0.0 + düşen kenar PV=5 ile düzeltildi.)"
    inputs = [TagSpec("acma_kapama", "açma_kapama", "%I0.0", "bool", False)]
    outputs = [TagSpec("motor", "motor", "%Q0.0", "bool", False)]
    internals = [
        TagSpec("calisma_sayisi", "Tamamlanan Çevrim (PV=5)", "%MW100", "int", 0),
        TagSpec("sure_et", "Periyot.ET (ms / 5000)", "%MD200", "int", 0),
    ]

    def _init_blocks(self) -> None:
        self.ton = TON(5000)
        self.ctu = CTU(5)
        self.n_motor = N_EDGE()
        self.p_sw = P_EDGE()

    def _step(self, dt_ms: int) -> None:
        sw_rise = self.p_sw(self.acma_kapama)
        motor_fall = self.n_motor(self.motor)
        r_ctu = sw_rise or (not self.acma_kapama)
        self.ctu(motor_fall and self.acma_kapama, r_ctu)
        self.calisma_sayisi = self.ctu.cv
        self.ton(self.acma_kapama and (not self.ctu.q) and (not self.ton.q), dt_ms)
        self.sure_et = self.ton.et_ms
        self.motor = self.acma_kapama and (not self.ctu.q) and (self.ton.et_ms < 3000)

    def test(self) -> None:
        self.reset()
        self.acma_kapama = True
        on_runs = 0
        prev = False
        for _ in range(300):  # 30 saniye
            self.scan(100)
            if self.motor and not prev:
                on_runs += 1
            prev = self.motor
        assert on_runs == 5 and self.calisma_sayisi == 5 and self.motor is False
        self.acma_kapama = False; self.scan(100)
        assert self.calisma_sayisi == 0


class Ch12Ex13UcKademeliDirenc(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö13"
    title = "Örnek 13: 3 Kademeli Dirençle Yol Verme"
    pages = "s. 361-362"
    description = "Start (%I0.0) ile şebeke (%Q0.0) devreye girer; 5s, 10s, 15s'de R1, R2, R3 dirençleri devreden çıkar. Stop (%I0.1) veya aşırı akım (%I0.2) NC'dir. (PDF'deki == yerine >= kullanıldı.)"
    inputs = [
        TagSpec("start", "start", "%I0.0", "bool", False),
        TagSpec("stop", "stop (NC)", "%I0.1", "bool", True, is_nc=True),
        TagSpec("asiri_akim", "aşırı_akım (NC)", "%I0.2", "bool", True, is_nc=True),
    ]
    outputs = [
        TagSpec("sebeke", "şebeke_rölesi", "%Q0.0", "bool", False),
        TagSpec("r1", "R1_röle (5s)", "%Q0.1", "bool", False, color="amber"),
        TagSpec("r2", "R2_röle (10s)", "%Q0.2", "bool", False, color="amber"),
        TagSpec("r3", "R3_röle (15s)", "%Q0.3", "bool", False, color="blue"),
    ]
    internals = [TagSpec("sure_et", "Süre.ET (ms)", "%DB1.ET", "int", 0)]

    def _init_blocks(self) -> None:
        self.ton = TON(15000)

    def _step(self, dt_ms: int) -> None:
        if self.start:
            self.sebeke = True
        if (not self.stop) or (not self.asiri_akim):
            # RESET_BF(Q0.0, 4) — durdurma baskın
            self.sebeke = self.r1 = self.r2 = self.r3 = False
        self.ton(self.sebeke, dt_ms)
        self.sure_et = self.ton.et_ms
        if self.sebeke:
            if self.ton.et_ms >= 5000:
                self.r1 = True
            if self.ton.et_ms >= 10000:
                self.r2 = True
            if self.ton.q:
                self.r3 = True

    def test(self) -> None:
        self.reset()
        self.start = True; self.scan(100); self.start = False
        assert self.sebeke and not self.r1 and not self.r2 and not self.r3
        self.run_ms(4900, 100); assert self.r1 and not self.r2
        self.run_ms(5000, 100); assert self.r2 and not self.r3
        self.run_ms(5000, 100); assert self.r3
        self.stop = False; self.scan(100)
        assert not (self.sebeke or self.r1 or self.r2 or self.r3)


class Ch12Ex14UcArdisikBant(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö14"
    title = "Örnek 14: 3 Ardışık Bant Doldurma Tesisi"
    pages = "s. 363-365"
    description = "Start: Bant3 (0s) -> Bant2 (3s) -> Bant1 (6s). Stop (NC): Bant1 (0s) -> Bant2 (5s) -> Bant3 (10s). Acil Stop (NC) hepsini keser. Termikler (NC) kademeli durdurur, düzelince devam eder."
    inputs = [
        TagSpec("acil_stop", "acil_stop (NC)", "%I0.0", "bool", True, is_nc=True),
        TagSpec("start", "start", "%I0.1", "bool", False),
        TagSpec("stop", "stop (NC)", "%I0.2", "bool", True, is_nc=True),
        TagSpec("t1", "bant1_termiği (NC)", "%I0.3", "bool", True, is_nc=True),
        TagSpec("t2", "bant2_termiği (NC)", "%I0.4", "bool", True, is_nc=True),
        TagSpec("t3", "bant3_termiği (NC)", "%I0.5", "bool", True, is_nc=True),
    ]
    outputs = [
        TagSpec("m1", "bant1_motoru", "%Q0.0", "bool", False),
        TagSpec("m2", "bant2_motoru", "%Q0.1", "bool", False, color="blue"),
        TagSpec("m3", "bant3_motoru", "%Q0.2", "bool", False, color="amber"),
    ]
    internals = [
        TagSpec("dur_bit", "Durdurma Sekansı", "%Q0.6", "bool", False),
        TagSpec("t_b2_start", "Bant2 Kalkış.ET (ms)", "%DB1.ET", "int", 0),
        TagSpec("t_b2_stop", "Bant2 Duruş.ET (ms)", "%DB3.ET", "int", 0),
    ]

    def _init_blocks(self) -> None:
        self.sr_b3, self.sr_b2, self.sr_b1, self.sr_dur = SR(), SR(), SR(), SR()
        self.ton_b2_on = TON(3000)
        self.ton_b1_on = TON(3000)
        self.ton_b2_off = TON(5000)
        self.ton_b3_off = TON(5000)

    def _step(self, dt_ms: int) -> None:
        estop = not self.acil_stop
        self.dur_bit = self.sr_dur(not self.stop, (not self.sr_b3.q) or estop)
        b2_off_q = self.ton_b2_off(self.dur_bit, dt_ms)
        b3_off_q = self.ton_b3_off(b2_off_q, dt_ms)
        self.t_b2_stop = self.ton_b2_off.et_ms

        b3 = self.sr_b3(self.start and (not self.dur_bit), estop or b3_off_q)
        b2_on_q = self.ton_b2_on(b3 and (not self.dur_bit), dt_ms)
        self.t_b2_start = self.ton_b2_on.et_ms
        b2 = self.sr_b2(b2_on_q and (not self.dur_bit), estop or b2_off_q)
        b1_on_q = self.ton_b1_on(b2 and (not self.dur_bit), dt_ms)
        b1 = self.sr_b1(b1_on_q and (not self.dur_bit), estop or self.dur_bit)

        self.m3 = b3 and self.t3
        self.m2 = b2 and self.t2 and self.t3
        self.m1 = b1 and self.t1 and self.t2 and self.t3

    def test(self) -> None:
        self.reset()
        self.start = True; self.scan(100); self.start = False
        assert self.m3 and not self.m2 and not self.m1
        self.run_ms(3000, 100); assert self.m3 and self.m2 and not self.m1
        self.run_ms(3000, 100); assert self.m3 and self.m2 and self.m1
        # Termik 2 -> m1 ve m2 durur, m3 devam eder; düzelince geri gelir
        self.t2 = False; self.scan(100); assert self.m3 and not self.m2 and not self.m1
        self.t2 = True; self.scan(100); assert self.m3 and self.m2 and self.m1
        # Normal Stop -> m1 hemen, m2 5s sonra, m3 10s sonra durur
        self.stop = False; self.scan(100); self.stop = True
        assert not self.m1 and self.m2 and self.m3
        self.run_ms(5000, 100); assert not self.m2 and self.m3
        self.run_ms(5000, 100); assert not self.m3


class Ch12Ex15FirinKapisi(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö15"
    title = "Örnek 15: Fırın Kapısı (6s Oto Kapama & Optik Engel)"
    pages = "s. 366-368"
    description = "Açma (%I0.0) ile kapı açılır; kapı_açık (%I0.3) 6s sonra veya kapama (%I0.1) ile kapanır. Optik engel (%I0.5=1) kapamayı duraklatır, engel kalkınca devam eder. (PDF s.368 adres karışıklığı etiket tablosuna göre düzeltildi.)"
    inputs = [
        TagSpec("acma", "açma (S1)", "%I0.0", "bool", False),
        TagSpec("kapama", "kapama (S2)", "%I0.1", "bool", False),
        TagSpec("dur", "dur (S3)", "%I0.2", "bool", False),
        TagSpec("kapi_acik", "kapı_açık (S4)", "%I0.3", "bool", False),
        TagSpec("kapi_kapali", "kapı_kapalı (S5)", "%I0.4", "bool", True),
        TagSpec("optik", "optik_sinyal_verici (L1=Engel)", "%I0.5", "bool", False),
    ]
    outputs = [
        TagSpec("kapi_ac", "kapı_aç", "%Q0.0", "bool", False),
        TagSpec("kapi_kapa", "kapı_kapa", "%Q0.1", "bool", False, color="blue"),
    ]
    internals = [
        TagSpec("kapama_hafiza", "Kapama Hafızası", "%M0.0", "bool", False),
        TagSpec("sure_et", "Oto Kapama.ET (ms / 6000)", "%DB3.ET", "int", 0),
    ]

    def _init_blocks(self) -> None:
        self.sr_ac = SR()
        self.sr_kapa = SR()
        self.ton = TON(6000)

    def _step(self, dt_ms: int) -> None:
        self.ton(self.kapi_acik, dt_ms)
        self.sure_et = self.ton.et_ms
        ac_mem = self.sr_ac(self.acma and (not self.sr_kapa.q), self.kapi_acik or self.dur or self.kapama)
        self.kapama_hafiza = self.sr_kapa(
            (self.kapama or self.ton.q) and (not ac_mem),
            self.dur or self.kapi_kapali or self.acma,
        )
        self.kapi_ac = ac_mem and (not self.kapama_hafiza)
        self.kapi_kapa = self.kapama_hafiza and (not self.optik) and (not self.kapi_ac)

    def test(self) -> None:
        self.reset()
        self.acma = True; self.scan(100); self.acma = False
        assert self.kapi_ac and not self.kapi_kapa
        self.kapi_kapali = False; self.kapi_acik = True
        self.run_ms(6000, 100)
        assert not self.kapi_ac and self.kapi_kapa
        self.kapi_acik = False; self.optik = True; self.scan(100)
        assert not self.kapi_kapa and self.kapama_hafiza  # engel duraklattı
        self.optik = False; self.scan(100)
        assert self.kapi_kapa  # engel kalkınca devam
        self.kapi_kapali = True; self.scan(100)
        assert not self.kapi_kapa


class Ch12Ex16Ambalajlama05Hz(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö16"
    title = "Örnek 16: 5'erli Ambalajlama + 0.5 Hz Flaşör"
    pages = "s. 369-370"
    description = "5 parça sonrası bant durur; 5s içinde paket değişmezse arıza_lambası (%Q0.1) 0.5 Hz (1s ON / 1s OFF) yanıp söner."
    inputs = [
        TagSpec("start", "start", "%I0.0", "bool", False),
        TagSpec("stop", "stop (NC)", "%I0.1", "bool", True, is_nc=True),
        TagSpec("paket_yerinde", "paket_yerinde_sensörü", "%I0.2", "bool", False),
        TagSpec("ariza", "arıza_sensörü", "%I0.3", "bool", False),
        TagSpec("sayma", "sayma_sensörü", "%I0.4", "bool", False),
    ]
    outputs = [
        TagSpec("motor", "motor", "%Q0.0", "bool", False),
        TagSpec("ariza_lambasi", "arıza_lambası (0.5 Hz)", "%Q0.1", "bool", False, color="red"),
        TagSpec("sayici_icerigi", "sayıcı_içeriği", "%MW10", "int", 0),
    ]
    internals = [TagSpec("kald_et", "Kaldırma.ET (ms / 5000)", "%DB3.ET", "int", 0)]

    def _init_blocks(self) -> None:
        self.p_paket = P_EDGE()
        self.ctu = CTU(5)
        self.sr_m = SR()
        self.ton_5s = TON(5000)
        self.tp_2s = TP(2000)

    def _step(self, dt_ms: int) -> None:
        kenar = self.p_paket(self.paket_yerinde)
        self.ctu(self.start and self.sayma, kenar or (not self.stop))
        self.sayici_icerigi = self.ctu.cv
        m_mem = self.sr_m(self.start and kenar, self.ctu.q or (not self.stop))
        self.motor = m_mem and (not self.ariza)
        t5_q = self.ton_5s(self.start and self.paket_yerinde and self.ctu.q, dt_ms)
        self.kald_et = self.ton_5s.et_ms
        tp_q = self.tp_2s(t5_q and (not self.tp_2s.q), dt_ms)
        # Not: PDF NW4'te <=1000ms karşılaştırıcısı TP.Q çıkışından beslendiği için tp_q ile şartlanır.
        self.ariza_lambasi = t5_q and tp_q and (self.tp_2s.et_ms <= 1000)

    def test(self) -> None:
        self.reset()
        self.start = True; self.paket_yerinde = True; self.scan(100)
        assert self.motor is True
        for _ in range(5):
            self.sayma = True; self.scan(100); self.sayma = False; self.scan(100)
        assert self.sayici_icerigi == 5 and self.motor is False
        self.run_ms(5000, 100)
        # 0.5 Hz flaşör: 1s ON, 1s OFF
        self.run_ms(500, 100); assert self.ariza_lambasi is True
        self.run_ms(1000, 100); assert self.ariza_lambasi is False


class Ch12Ex17MerdivenAydinlatma(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö17"
    title = "Örnek 17: 5 Katlı Apartman Merdiven Aydınlatması"
    pages = "s. 371-372"
    description = "Kısa basma: tüm katlar 10s yanar. 2s basılı tutma: sürekli yanma. Sürekli yanmayı kapatmak için 1s içinde 2 kez basılır."
    inputs = [
        TagSpec("k1", "kat1_buton", "%I0.0", "bool", False),
        TagSpec("k2", "kat2_buton", "%I0.1", "bool", False),
        TagSpec("k3", "kat3_buton", "%I0.2", "bool", False),
        TagSpec("k4", "kat4_buton", "%I0.3", "bool", False),
        TagSpec("k5", "kat5_buton", "%I0.4", "bool", False),
    ]
    outputs = [
        TagSpec("l1", "kat1_lamba", "%Q0.0", "bool", False, color="amber"),
        TagSpec("l2", "kat2_lamba", "%Q0.1", "bool", False, color="amber"),
        TagSpec("l3", "kat3_lamba", "%Q0.2", "bool", False, color="amber"),
        TagSpec("l4", "kat4_lamba", "%Q0.3", "bool", False, color="amber"),
        TagSpec("l5", "kat5_lamba", "%Q0.4", "bool", False, color="amber"),
    ]
    internals = [
        TagSpec("uzun_yanma", "Sürekli Yanma Modu", "%M0.1", "bool", False),
        TagSpec("normal_et", "Normal 10s.ET (ms)", "%DB4.ET", "int", 0),
        TagSpec("sond_cv", "Çift Basış Sayacı", "%DB7.CV", "int", 0),
    ]

    def _init_blocks(self) -> None:
        self.n_btn = N_EDGE()
        self.tp_norm = TP(10000)
        self.ton_2s = TON(2000)
        self.sr_uzun = SR()
        self.tof_bekle = TOF(1000)
        self.tp_kap = TP(1000)
        self.ctu_sond = CTU(2)

    def _step(self, dt_ms: int) -> None:
        btn = self.k1 or self.k2 or self.k3 or self.k4 or self.k5
        uzun_sure_q = self.ton_2s(btn, dt_ms)
        kap_q = self.tp_kap(btn, dt_ms)
        sond_q = self.ctu_sond(btn, uzun_sure_q or (not kap_q))
        self.sond_cv = self.ctu_sond.cv
        uzun_sondurme = sond_q and self.sr_uzun.q
        self.uzun_yanma = self.sr_uzun(uzun_sure_q, uzun_sondurme)
        bekle_q = self.tof_bekle(self.uzun_yanma, dt_ms)
        norm_q = self.tp_norm(self.n_btn(btn) and (not bekle_q), dt_ms)
        self.normal_et = self.tp_norm.et_ms
        out = norm_q or self.uzun_yanma
        self.l1 = self.l2 = self.l3 = self.l4 = self.l5 = out

    def test(self) -> None:
        self.reset()
        # Kısa basma -> bırakınca 10s yanar
        self.k1 = True; self.scan(100); self.k1 = False; self.scan(100)
        assert self.l1 and self.l5 and not self.uzun_yanma
        self.run_ms(10000, 100); assert not self.l1
        # 2s basılı tutma -> sürekli yanma
        self.k3 = True; self.run_ms(2000, 100); self.k3 = False
        self.run_ms(5000, 100); assert self.uzun_yanma and self.l1
        # 1s içinde 2 kez basma -> temiz kapanış (10s normal yanmayı tetiklemez)
        self.k2 = True; self.scan(100); self.k2 = False; self.scan(100)
        self.k2 = True; self.scan(100); self.k2 = False; self.scan(100)
        assert not self.uzun_yanma and not self.l1


class Ch12Ex18AsansorYukleme(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö18"
    title = "Örnek 18: Asansör Yükleme Düzeneği (5 Durum)"
    pages = "s. 373-375"
    description = "Asansör aşağıdayken Start ile bant + 1 Hz parça sürme çalışır. 5 pakette asansör yukarı çıkar, 5s frenleyip bekler ve iner. Stop (NC) frenler. (PDF soğuk başlangıç: durum0=True başlatıldı.)"
    inputs = [
        TagSpec("start", "start", "%I0.0", "bool", False),
        TagSpec("stop", "stop (NC)", "%I0.1", "bool", True, is_nc=True),
        TagSpec("sayma", "sayma_sensörü", "%I0.2", "bool", False),
        TagSpec("asagida", "asansör_aşağıda", "%I0.3", "bool", True),
        TagSpec("yukarida", "asansör_yukarıda", "%I0.4", "bool", False),
    ]
    outputs = [
        TagSpec("bant", "bant_motoru", "%Q0.0", "bool", False),
        TagSpec("yukari", "asansör_yukarı", "%Q0.1", "bool", False, color="blue"),
        TagSpec("asagi", "asansör_aşağı", "%Q0.2", "bool", False, color="blue"),
        TagSpec("kilit", "asansör_kilitleme (Fren)", "%Q0.3", "bool", False, color="red"),
        TagSpec("surme", "parça_sürme (1 Hz)", "%Q0.4", "bool", False, color="amber"),
    ]
    internals = [
        TagSpec("durum", "Aktif Durum (0..4)", "M0.0-4", "int", 0),
        TagSpec("paket_cv", "Paket Sayısı (PV=5)", "%DB2.CV", "int", 0),
        TagSpec("bekle_et", "Üst Bekleme.ET (ms)", "%DB1.ET", "int", 0),
    ]

    def _init_blocks(self) -> None:
        self.d0 = SR(True)   # Soğuk başlangıçta asansör aşağıda hazır
        self.d1, self.d2, self.d3, self.d4 = SR(), SR(), SR(), SR()
        self.ton_5s = TON(5000)
        self.ctu = CTU(5)
        self.tp_1hz = TP(1000)

    def _step(self, dt_ms: int) -> None:
        stop_pressed = not self.stop
        self.ctu(self.sayma, self.d0.q)
        self.paket_cv = self.ctu.cv
        bekle_q = self.ton_5s(self.d3.q, dt_ms)
        self.bekle_et = self.ton_5s.et_ms

        d0_p, d1_p, d2_p, d3_p, d4_p = self.d0.q, self.d1.q, self.d2.q, self.d3.q, self.d4.q
        t_0_to_1 = d0_p and self.start and (not stop_pressed)
        t_1_to_2 = d1_p and self.ctu.q and (not stop_pressed)
        t_2_to_3 = (d2_p and self.yukarida) or stop_pressed
        t_3_to_4 = d3_p and bekle_q and (not stop_pressed)
        t_4_to_0 = d4_p and self.asagida and (not stop_pressed)

        self.d0(t_4_to_0, t_0_to_1)
        self.d1(t_0_to_1, t_1_to_2 or stop_pressed)
        self.d2(t_1_to_2, t_2_to_3 or stop_pressed)
        self.d3(t_2_to_3, t_3_to_4 and (not stop_pressed))
        self.d4(t_3_to_4, t_4_to_0 or stop_pressed)

        self.bant = self.d1.q
        self.yukari = self.d2.q
        self.asagi = self.d4.q
        self.kilit = self.d3.q

        tp_q = self.tp_1hz(self.bant and (not self.tp_1hz.q), dt_ms)
        self.surme = self.bant and tp_q and (self.tp_1hz.et_ms <= 500)

        self.durum = 0 if self.d0.q else (1 if self.d1.q else (2 if self.d2.q else (3 if self.d3.q else (4 if self.d4.q else -1))))

    def test(self) -> None:
        self.reset()
        self.start = True; self.scan(100); self.start = False
        assert self.bant is True and self.surme is True
        for _ in range(5):
            self.sayma = True; self.scan(100); self.sayma = False; self.scan(100)
        assert self.yukari is True and self.bant is False
        self.asagida = False; self.yukarida = True; self.scan(100)
        assert self.kilit is True and self.yukari is False
        self.run_ms(5000, 100); self.scan(100)
        assert self.asagi is True and self.kilit is False
        self.yukarida = False; self.asagida = True; self.scan(100)
        assert self.asagi is False and self.durum == 0
        # Stop frenleme testi
        self.start = True; self.scan(100); self.start = False
        assert self.bant is True
        self.stop = False; self.scan(100)
        assert self.bant is False and self.kilit is True


class Ch12Ex19SabitIvmeliMotor(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö19"
    title = "Örnek 19: Sabit İvmeli Hızlanma / Yavaşlama"
    pages = "s. 376-377"
    description = "Start (%I0.0) ile 10 Hz saatte ~10s içinde 0->27648 (0..10V) hızlanır; Stop (%I0.1, NC) ile aynı ivmeyle yavaşlayıp durur."
    inputs = [
        TagSpec("start", "start", "%I0.0", "bool", False),
        TagSpec("stop", "stop (NC)", "%I0.1", "bool", True, is_nc=True),
    ]
    outputs = [
        TagSpec("analog_cikis", "analog_çıkış (0..27648)", "%QW80", "int", 0),
        TagSpec("volt", "Motor Gerilimi (V)", "V_OUT", "float", 0.0),
    ]
    internals = [
        TagSpec("motor_hafiza", "motor_hafıza", "%M0.0", "bool", False),
        TagSpec("sayici_int", "Hız Kademesi (0..100)", "%MW50", "int", 0),
    ]

    def _init_blocks(self) -> None:
        self.sr = SR()
        self.tp = TP(100)
        self.ctud = CTUD(100)

    def _step(self, dt_ms: int) -> None:
        self.motor_hafiza = self.sr(self.start, not self.stop)
        tp_q = self.tp(not self.tp.q, dt_ms)
        clk_10hz = tp_q and (self.tp.et_ms <= 50)
        cu = clk_10hz and self.motor_hafiza and (not self.ctud.qu)
        cd = clk_10hz and (not self.motor_hafiza) and (not self.ctud.qd)
        self.ctud(cu, cd, False, False)
        self.sayici_int = self.ctud.cv
        self.analog_cikis = int(round(float(self.sayici_int) * 276.48))
        self.volt = round((self.analog_cikis / 27648.0) * 10.0, 2)

    def test(self) -> None:
        self.reset()
        self.start = True; self.scan(25); self.start = False
        for _ in range(600):
            self.scan(25)
            if self.sayici_int == 100:
                break
        assert self.sayici_int == 100 and self.analog_cikis == 27648
        self.stop = False; self.scan(25); self.stop = True
        for _ in range(600):
            self.scan(25)
            if self.sayici_int == 0:
                break
        assert self.sayici_int == 0 and self.analog_cikis == 0


class Ch12Ex20KazanKontrol(SimBase):
    chapter = "12. PLC Uygulamaları"
    code = "12.Ö20"
    title = "Örnek 20: Kazan Dolum / Isıtma / Karıştırma / Boşaltma"
    pages = "s. 378-380"
    description = "Start -> Y1 %50'ye (13824) doldurur -> H 5s ısıtır -> Y2 %100'e (27648) doldurur -> Karıştırıcı 10s'de 0..27648 rampa yapıp durur -> Y3 boşaltır. (PDF NW4: karıştırma bitişinde QW80=0 sıfırlaması düzeltildi.)"
    inputs = [
        TagSpec("start", "start", "%I0.0", "bool", False),
        TagSpec("seviye", "ultrasonik_sensör (0..27648)", "%IW64", "int", 0, 0, 27648),
    ]
    outputs = [
        TagSpec("y1", "doldurma_vanası1 (Y1)", "%Q0.0", "bool", False),
        TagSpec("y2", "doldurma_vanası2 (Y2)", "%Q0.1", "bool", False, color="blue"),
        TagSpec("y3", "boşaltma_vanası (Y3)", "%Q0.2", "bool", False, color="red"),
        TagSpec("isitici", "ısıtıcı (H, 5s)", "%Q0.3", "bool", False, color="amber"),
        TagSpec("karistirici", "karıştırma_motoru (QW80)", "%QW80", "int", 0),
    ]
    internals = [
        TagSpec("yari_dolu", "kazan_yarı_dolu (>=13824)", "%M0.0", "bool", False),
        TagSpec("tam_dolu", "kazan_tam_dolu (>=27648)", "%M0.1", "bool", False),
        TagSpec("karistir_et", "Karıştırma.ET (ms / 10000)", "%MD50", "int", 0),
    ]

    def _init_blocks(self) -> None:
        self.sr_y1, self.sr_y2, self.sr_y3 = SR(), SR(), SR()
        self.tp_h = TP(5000)
        self.tp_m = TP(10000)
        self.n_h = N_EDGE()
        self.n_m = N_EDGE()

    def _step(self, dt_ms: int) -> None:
        self.yari_dolu = self.seviye >= 13824
        self.tam_dolu = self.seviye >= 27648

        self.y1 = self.sr_y1(self.start, self.yari_dolu)
        if self.y1:
            self.sr_y3.q = False

        self.isitici = self.tp_h(self.yari_dolu and (not self.sr_y3.q), dt_ms)
        self.y2 = self.sr_y2(self.n_h(self.isitici), self.tam_dolu)

        m_q = self.tp_m(self.tam_dolu and (not self.sr_y3.q), dt_ms)
        self.karistir_et = self.tp_m.et_ms
        if m_q:
            self.karistirici = min(27648, int(round(self.tp_m.et_ms * 2.7648)))
        else:
            self.karistirici = 0
        if self.n_m(m_q):
            self.sr_y3.q = True
        self.y3 = self.sr_y3.q

    def test(self) -> None:
        self.reset()
        self.start = True; self.scan(100); self.start = False
        assert self.y1 and not self.y3
        self.seviye = 13824; self.scan(100)
        assert not self.y1 and self.isitici
        self.run_ms(4900, 100)
        assert not self.isitici and self.y2
        self.seviye = 27648; self.scan(100)
        assert not self.y2 and self.karistirici > 0
        self.run_ms(5000, 100); assert 13000 < self.karistirici < 15000
        self.run_ms(5000, 100); assert self.karistirici == 0 and self.y3
        self.seviye = 0; self.start = True; self.scan(100); self.start = False
        assert self.y1 and not self.y3


# =============================================================================
# 10. TÜM 65 SİMÜLASYON KAYIT LİSTESİ
# =============================================================================

SIMULATIONS: List[type] = [
    # Bölüm 6 (9)
    Ch06Fn01TP, Ch06Fn02TON, Ch06Fn03TOF, Ch06Fn04TONR,
    Ch06Ex01HidrolikPres, Ch06Ex02KaynakHavalandirma, Ch06Ex03Darbe1Hz,
    Ch06Ex04YildizUcgen, Ch06Ex05KesikliMotorSure,
    # Bölüm 7 (9)
    Ch07Fn01CTU, Ch07Fn02CTD, Ch07Fn03CTUD,
    Ch07Ex01BesBasistaLamba, Ch07Ex02YirmiPaketliDepo, Ch07Ex03AsansorKisiSayisi,
    Ch07Ex04ParcaGruplama, Ch07Ex05SandikYikama, Ch07Ex06BeserliAmbalajlama,
    # Bölüm 8 (8)
    Ch08Fn01Move, Ch08Fn02Karsilastiricilar, Ch08Fn03InOutRange,
    Ch08Ex01AyarlanabilirAlarm, Ch08Ex02AralikKontrol, Ch08Ex03OtoparkDoluluk,
    Ch08Ex04SiraliIkiMotor, Ch08Ex05TrafikIsiklari,
    # Bölüm 9 (12)
    Ch09Fn01DortIslemMod, Ch09Fn02IsaretSaymaMinMax, Ch09Fn03UsKokLogKesir,
    Ch09Fn04Trigonometrik, Ch09Fn05Calculate,
    Ch09Ex01PistonHizi, Ch09Ex02UsluSayi, Ch09Ex03Log10, Ch09Ex04Hipotenus,
    Ch09Ex05TamFonksiyonluSayici, Ch09Ex06TekFazliMotorGuc, Ch09Ex07SilindirKazanHacmi,
    # Bölüm 10 (3)
    Ch10Fn01ConvYuvarlama, Ch10Fn02ScaleNorm, Ch10Ex01KazanSicakligi,
    # Bölüm 11 (4)
    Ch11Ex01AnalogGirisCikis, Ch11Ex02UcgenDalga, Ch11Ex03TankDoluluk, Ch11Ex04SuSicakligi,
    # Bölüm 12 (20)
    Ch12Ex01DortAnahtar, Ch12Ex02UcgenPres, Ch12Ex03HirsizAlarmi, Ch12Ex04UcAnahtarAydinlatma,
    Ch12Ex05UcPompaDortLamba, Ch12Ex06OtoparkHavalandirma, Ch12Ex07KimyasalReaksiyon,
    Ch12Ex08UcBantliKonveyor, Ch12Ex09MotorBaslatDurdur, Ch12Ex10DortTankGucSiniri,
    Ch12Ex11HidrolikPresCiftEtkili, Ch12Ex12KaristirmaBesCevrim, Ch12Ex13UcKademeliDirenc,
    Ch12Ex14UcArdisikBant, Ch12Ex15FirinKapisi, Ch12Ex16Ambalajlama05Hz,
    Ch12Ex17MerdivenAydinlatma, Ch12Ex18AsansorYukleme, Ch12Ex19SabitIvmeliMotor,
    Ch12Ex20KazanKontrol,
]


# =============================================================================
# 11. OTOMATİK DOĞRULAMA TESTİ (--test)
# =============================================================================

def run_all_tests() -> int:
    passed = 0
    failed = 0
    for idx, cls in enumerate(SIMULATIONS, 1):
        sim = cls()
        try:
            # Etiket bütünlüğü denetimi
            for t in sim.inputs + sim.outputs + sim.internals:
                assert hasattr(sim, t.key), f"Eksik etiket niteliği: {t.key}"
            sim.test()
            sim.reset()
            sim.scan(100)
            passed += 1
        except Exception as exc:
            failed += 1
            print(f"[FAIL] {idx:02d}. {cls.code} {cls.title}: {exc}")
    print(f"TEST SONUCU: {passed}/{len(SIMULATIONS)} PASS, {failed} FAIL")
    return 0 if failed == 0 else 1


# =============================================================================
# 12. ETKİLEŞİMLİ TERMİNAL MENÜSÜ (--cli)
# =============================================================================

def _fmt_val(v: Any) -> str:
    if isinstance(v, bool):
        return "1 (ON)" if v else "0 (OFF)"
    if isinstance(v, float):
        return f"{v:.4f}"
    return str(v)


def _print_sim_status(sim: SimBase) -> None:
    print(f"\n--- [{sim.code}] {sim.title} ({sim.pages}) | t = {sim.time_ms} ms ---")
    if sim.inputs:
        print("  GİRİŞLER:")
        for t in sim.inputs:
            nc = " [NC]" if t.is_nc else ""
            print(f"    {t.addr:8s} {t.key:16s} ({t.label}{nc}) = {_fmt_val(getattr(sim, t.key))}")
    if sim.outputs:
        print("  ÇIKIŞLAR:")
        for t in sim.outputs:
            print(f"    {t.addr:8s} {t.key:16s} ({t.label}) = {_fmt_val(getattr(sim, t.key))}")
    if sim.internals:
        print("  DAHİLİ:")
        for t in sim.internals:
            print(f"    {t.addr:8s} {t.key:16s} ({t.label}) = {_fmt_val(getattr(sim, t.key))}")


def run_cli() -> None:
    print("=== Siemens S7-1200 PLC Simülatörü (CLI Modu — 65 Simülasyon) ===")
    print("Komutlar: list, open <no|kod>, test_all, quit")
    current: Optional[SimBase] = None

    while True:
        prompt = f"PLC[{current.code}]> " if current else "PLC[Menü]> "
        try:
            line = input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            if current:
                current.scan(100)
                _print_sim_status(current)
            continue

        parts = line.split()
        cmd = parts[0].lower()

        if cmd in ("quit", "exit", "q"):
            break
        elif cmd == "list":
            last_ch = None
            for i, cls in enumerate(SIMULATIONS, 1):
                if cls.chapter != last_ch:
                    print(f"\n[{cls.chapter}]")
                    last_ch = cls.chapter
                print(f"  {i:2d}. {cls.code:6s} {cls.title} ({cls.pages})")
        elif cmd == "test_all":
            run_all_tests()
        elif cmd == "open" and len(parts) >= 2:
            target = parts[1].lower()
            found = None
            if target.isdigit() and 1 <= int(target) <= len(SIMULATIONS):
                found = SIMULATIONS[int(target) - 1]
            else:
                for cls in SIMULATIONS:
                    if cls.code.lower() == target:
                        found = cls
                        break
            if found:
                current = found()
                print(f"\nAçıldı: [{current.code}] {current.title} ({current.pages})")
                print(f"Açıklama: {current.description}")
                print("Komutlar: set <tag> <val>, pulse <tag> [ms], step [ms], run <ms> [dt], status, test, reset, back, quit")
                _print_sim_status(current)
            else:
                print(f"Simülasyon bulunamadı: {parts[1]}")
        elif current is None:
            print("Önce 'list' ile listeyi görün ve 'open <no>' ile bir simülasyon açın.")
        elif cmd == "back":
            current = None
        elif cmd == "status":
            _print_sim_status(current)
        elif cmd == "reset":
            current.reset()
            print("Simülasyon sıfırlandı.")
            _print_sim_status(current)
        elif cmd == "test":
            try:
                current.test()
                current.reset()
                print(f"PASS: [{current.code}] {current.title}")
            except Exception as exc:
                print(f"FAIL: {exc}")
        elif cmd == "step":
            dt = int(parts[1]) if len(parts) > 1 else 100
            current.scan(dt)
            _print_sim_status(current)
        elif cmd == "run" and len(parts) >= 2:
            total = int(parts[1])
            dt = int(parts[2]) if len(parts) > 2 else 100
            current.run_ms(total, dt)
            _print_sim_status(current)
        elif cmd == "set" and len(parts) >= 3:
            ok, msg = current.set_tag(parts[1], parts[2])
            print(msg)
            if ok:
                current.scan(0)
                _print_sim_status(current)
        elif cmd == "pulse" and len(parts) >= 2:
            dt = int(parts[2]) if len(parts) > 2 else 100
            ok, msg = current.set_tag(parts[1], "1")
            if ok:
                current.scan(dt)
                current.set_tag(parts[1], "0")
                current.scan(dt)
                _print_sim_status(current)
            else:
                print(msg)
        else:
            print("Bilinmeyen komut. Yardım: list, open, set, pulse, step, run, status, test, reset, back, quit")




# =============================================================================
# 13. LADDER DİYAGRAMI, MANTIK ETİKETLERİ VE FİZİKSEL SİSTEM MOTORU (65 SİMÜLASYON)
# =============================================================================

SIM_META = {
    # Bölüm 6
    "6.F1": ("Q0.0 = TP(IN=I0.0, PT=T#10s)", "lamp", False),
    "6.F2": ("Q0.0 = TON(IN=I0.0, PT=T#10s)", "lamp", False),
    "6.F3": ("Q0.0 = TOF(IN=I0.0, PT=T#10s)", "lamp", False),
    "6.F4": ("Q0.0 = TONR(IN=I0.0, R=I0.1, PT=T#10s)", "lamp", False),
    "6.Ö1": ("Q0.0 = SR(I0.0 & I0.1, TON(I0.2, 3s)) | Q0.1 = SR(TON.Q, I0.1)", "press", True),
    "6.Ö2": ("Q0.0 = TOF(IN=I0.0, PT=T#5s)", "fan", False),
    "6.Ö3": ("Q0.0 = TP(I0.0 & NOT Sonme.Q, 500ms) | Sonme = TP(NOT Q0.0, 500ms)", "scope", False),
    "6.Ö4": ("K1=SR(I0.0, ~I0.1|~I0.2) | K2=Yıldız (0..5s) | K3=Üçgen (>=5s)", "motor", False),
    "6.Ö5": ("Q0.0 = I0.0 | Q0.1 = TONR(IN=Q0.0, R=I0.1, PT=T#10s)", "motor", False),
    # Bölüm 7
    "7.F1": ("Q0.0 = CTU(CU=I0.0, R=I0.2, PV=3).Q", "lamp", False),
    "7.F2": ("Q0.5 = CTD(CD=I0.3, LD=I0.5, PV=3).Q", "lamp", False),
    "7.F3": ("Q0.5=QU(CV>=4) | Q0.6=QD(CV<=0) — CTUD(I0.2, I0.3, I0.4, I0.5)", "lamp", False),
    "7.Ö1": ("CTU(I0.0, N(Q0.0), PV=5) -> P_TRIG -> TOF(10s) -> Q0.0", "lamp", False),
    "7.Ö2": ("Q0.0 = SR(P(I0.0) & ~Q0.1, P(I0.2)) | Q0.1 = CTD(I0.2, I0.1, 20).Q", "warehouse", True),
    "7.Ö3": ("CTUD(I0.1, I0.2, PV=10) | Q0.0(S) = ~on_kişi & ~sıfır_kişi & I0.0 | Q0.0(R) = on_kişi | sıfır_kişi", "elevator", False),
    "7.Ö4": ("Q0.0 = SR(I0.0 & I0.1, I0.2) | CTU(I0.2, 5) -> Q0.1 = SR(QU & I0.1 & I0.3, I0.4)", "conveyor", True),
    "7.Ö5": ("Lamba=SR(I0.0, C.Q & I0.2) | Aşağı -> 3s TON -> Yukarı (3 Çevrim)", "wash", True),
    "7.Ö6": ("CTU(I0.0 & I0.4, 5) | Q0.0=M0.2 & ~I0.3 | Q0.1=TON(5s)", "conveyor", True),
    # Bölüm 8
    "8.F1": ("IF M0.0 THEN MOVE(IN -> MW102), Q0.0 = ENO", "math", False),
    "8.F2": ("Q0.0..Q0.5 = (MW100 ==, <>, >, >=, <, <= 5)", "lamp", False),
    "8.F3": ("Q0.0 = IN_RANGE(0 <= MW100 <= 100) | Q0.1 = OUT_RANGE", "lamp", False),
    "8.Ö1": ("MOVE(10s/20s/30s -> MD50) | Q0.0 = TON(I0.0, PT=MD50)", "lamp", False),
    "8.Ö2": ("Q0.0 = (IW0 >= 10 AND IW0 <= 20) ≡ IN_RANGE(10, IW0, 20)", "lamp", False),
    "8.Ö3": ("CTUD(I0.0, I0.1, 100) -> Boş(0), >0, >=50, >=90, Tam(100)", "parking", False),
    "8.Ö4": ("TON(14s) -> Q0.0 = (ET < 6s) | Q0.1 = (6s <= ET < 14s)", "motor", False),
    "8.Ö5": ("TON(64s) -> Yol1(Y:0-32, S:32-36/60-64, K:36-64) | Yol2(K/S/Y)", "traffic", False),
    # Bölüm 9
    "9.F1": ("EN=I0.0 -> ADD, SUB, MUL, DIV, MOD(MW100, MW102)", "math", False),
    "9.F2": ("ABS, NEG, INC(|P|), DEC(|P|), MIN, MAX", "math", False),
    "9.F3": ("EN=I0.0 -> SQR, SQRT, LN, EXP, FRAC, EXPT", "math", False),
    "9.F4": ("EN=I0.0 -> SIN, COS, TAN, ASIN, ACOS, ATAN (Rad)", "math", False),
    "9.F5": ("CALCULATE: MD116 := (MD100 + MD108) * MD112", "math", False),
    "9.Ö1": ("TP(N(I0.2), 1000s) | P(I0.3) -> MD100 = 100000 / ET_ms (mm/s)", "piston", True),
    "9.Ö2": ("MD8 = EXP(b * LN(a)) = a^b", "math", False),
    "9.Ö3": ("MD8 = LN(a) / LN(10) = log10(a)", "math", False),
    "9.Ö4": ("MD120 = SQRT(SQR(MD100) + SQR(MD104))", "math", False),
    "9.Ö5": ("MOVE(0/set) | P(I0.0)->+10 | P(I0.1)->-5 | Q0.0 = (MD104 >= 100)", "math", False),
    "9.Ö6": ("S = U·I | P = U·I·cosφ | Q = U·I·sin(acos(cosφ))", "motor", False),
    "9.Ö7": ("CALCULATE: MD108 = 3.1415927 * SQR(MD100) * MD104", "tank", False),
    # Bölüm 10
    "10.F1": ("EN=I0.0 -> CONV(Int->Real), ROUND, CEIL, FLOOR, TRUNC", "math", False),
    "10.F2": ("NORM_X=(VAL-MIN)/(MAX-MIN) | SCALE_X=VAL*(MAX-MIN)+MIN", "math", False),
    "10.Ö1": ("MD100 = SCALE_X(0..500°C, NORM_X(0..27648, IW64))", "tank", False),
    # Bölüm 11
    "11.Ö1": ("MW0 = MOVE(IW64) | QW80 = MOVE(MW2) [0..27648 <-> 0..10V]", "tank", False),
    "11.Ö2": ("TON(100ms, 10Hz) -> CTUD(0..100..0) -> QW80 = ROUND(CV * 276.48)", "scope", False),
    "11.Ö3": ("Q0.0=(IW64>=22118) | Q0.1=(IW64<=5530) | Q0.2=IN_RANGE(5531..22117)", "tank", False),
    "11.Ö4": ("MW100 = ROUND(IW64 / 276.48) ≡ SCALE_X(0..100, NORM_X(IW64))", "tank", False),
    # Bölüm 12
    "12.Ö1": ("Q0.0 = (I0.0 & I0.1 & ~I0.2 & ~I0.3) OR (~I0.0 & ~I0.1 & I0.2 & I0.3)", "lamp", False),
    "12.Ö2": ("Q0.0 = (B1&B2&~B3) OR (B1&~B2&B3) OR (~B1&B2&B3)", "press", False),
    "12.Ö3": ("Q0.0 = I0.0 AND (I0.1 OR I0.2)", "lamp", False),
    "12.Ö4": ("Q0.0 = S1 XOR S2 XOR S3", "lamp", False),
    "12.Ö5": ("Q0.0(0 Pompa) | Q0.1(1 Pompa) | Q0.2(2 Pompa) | Q0.3(3 Pompa)", "lamp", False),
    "12.Ö6": ("Kırmızı(0-1) | Sarı(2 = ~K & ~Y) | Yeşil(3-4)", "fan", False),
    "12.Ö7": ("EV=I0.0 | SG=I0.2 | H=I0.3|(I0.1&~I0.2&~I0.3) | KM=SG|H", "tank", False),
    "12.Ö8": ("Q0.2 = I0.2 & I0.6 & T1 & T2 & T3 | Q0.0 = I0.0 & ~Q0.1 & Q0.2", "conveyor", False),
    "12.Ö9": ("(a) SR(I0.0, I0.1) | (b) Q0.0 = (I0.0 OR Q0.0) AND NOT I0.1", "motor", False),
    "12.Ö10": ("P1(3kW), P2(2kW), P3(7kW), P4(5kW) | Toplam Güç <= 10 kW", "tank", True),
    "12.Ö11": ("Q0.1 = SR(I0.0 & I0.1, TON(I0.2, 3s)) | Q0.0 = SR(TON.Q, I0.1)", "press", True),
    "12.Ö12": ("Q0.0 = I0.0 & ~CTU(5).Q & (TON(5s).ET < 3s) [3s ON / 2s OFF × 5]", "motor", False),
    "12.Ö13": ("Q0.0(S)=I0.0 | R_BF(4)=~I0.1|~I0.2 | R1(5s), R2(10s), R3(15s)", "motor", False),
    "12.Ö14": ("Kalkış: B3(0s)->B2(3s)->B1(6s) | Duruş: B1(0s)->B2(5s)->B3(10s)", "conveyor", False),
    "12.Ö15": ("Aç: SR(I0.0, I0.3|I0.2|I0.1) | Kapa: SR(I0.1|TON(6s), I0.4|I0.2|I0.0) & ~I0.5", "door", True),
    "12.Ö16": ("CTU(5) -> TON(5s) -> TP(2s, ET<=1s) => Q0.1 (0.5 Hz Flaşör)", "conveyor", True),
    "12.Ö17": ("Kısa: TP(10s) | 2s Tut: SR(Sürekli) | 1s'de 2 Basış: Kapat", "building", False),
    "12.Ö18": ("5 Durum (D0..D4): 1Hz Sürme -> 5 Paket -> Yukarı -> 5s Fren -> Aşağı", "elevator", True),
    "12.Ö19": ("10Hz TP -> CTUD(0..100) -> QW80 = ROUND(CV * 276.48) [0..10V Rampa]", "scope", False),
    "12.Ö20": ("Y1(%50) -> H(5s) -> Y2(%100) -> Karıştırıcı(10s Rampa) -> Y3(Boşalt)", "tank", True),
}


def _c(style: str, label: str, addr: str, val: bool, input_key: Optional[str] = None) -> dict:
    passing = (not val) if style == "NC" else bool(val)
    return {"type": "contact", "style": style, "label": label, "addr": addr, "active": bool(val), "passing": passing, "input_key": input_key}


def _b(name: str, sub: str, info: str, active: bool, q: bool) -> dict:
    return {"type": "block", "name": name, "sub": sub, "info": info, "active": bool(active), "q": bool(q)}


def _coil(label: str, addr: str, active: bool, style: str = "()") -> dict:
    return {"type": "coil", "style": style, "label": label, "addr": addr, "active": bool(active)}


def _par(*branches: List[dict]) -> dict:
    return {"type": "parallel", "branches": list(branches)}


def _rung(title: str, nodes: List[dict]) -> dict:
    return {"title": title, "nodes": nodes}


def build_ladder(sim: SimBase) -> List[dict]:
    """Her simülasyon için canlı enerjilenen SVG Ladder diyagramı basamaklarını üretir."""
    c = sim.code

    # --- Bölüm 6 ---
    if c == "6.F1":
        return [_rung("NW1: TP Darbe Zamanlayıcısı", [_c("NO", "Buton", "I0.0", sim.buton, "buton"), _b("TP", "T#10s", f"ET={sim.z1_et}ms", sim.buton or sim.lamba, sim.lamba), _coil("Lamba", "Q0.0", sim.lamba)])]
    if c == "6.F2":
        return [_rung("NW1: TON Çekmede Gecikmeli", [_c("NO", "Buton", "I0.0", sim.buton, "buton"), _b("TON", "T#10s", f"ET={sim.z1_et}ms", sim.buton, sim.lamba), _coil("Lamba", "Q0.0", sim.lamba)])]
    if c == "6.F3":
        return [_rung("NW1: TOF Düşmede Gecikmeli", [_c("NO", "Buton", "I0.0", sim.buton, "buton"), _b("TOF", "T#10s", f"ET={sim.z1_et}ms", sim.buton or sim.lamba, sim.lamba), _coil("Lamba", "Q0.0", sim.lamba)])]
    if c == "6.F4":
        return [_rung("NW1: TONR Kalıcı Toplayıcı", [_c("NO", "Buton", "I0.0", sim.buton, "buton"), _b("TONR", f"R={int(sim.reset_in)} | 10s", f"ET={sim.z1_et}ms", sim.buton, sim.lamba), _coil("Lamba", "Q0.0", sim.lamba)])]
    if c == "6.Ö1":
        return [
            _rung("NW1: Pres Aşağı", [_c("NO", "Start", "I0.0", sim.start, "start"), _c("NO", "Yukarıda", "I0.1", sim.pres_yukarida, "pres_yukarida"), _b("SR", "R1=Bekl.Q", "Q0.0", sim.start and sim.pres_yukarida, sim.pres_asagi), _coil("Pres_aşağı", "Q0.0", sim.pres_asagi)]),
            _rung("NW2: 3s Bekleme", [_c("NO", "Aşağıda", "I0.2", sim.pres_asagida, "pres_asagida"), _b("TON", "T#3s", f"ET={sim.bekleme_et}ms", sim.pres_asagida, sim.ton_bekleme.q), _coil("Bekleme.Q", "DB2.Q", sim.ton_bekleme.q)]),
            _rung("NW3: Pres Yukarı", [_c("NO", "Bekleme.Q", "DB2.Q", sim.ton_bekleme.q), _b("SR", "R1=I0.1", "Q0.1", sim.ton_bekleme.q, sim.pres_yukari), _coil("Pres_yukarı", "Q0.1", sim.pres_yukari)]),
        ]
    if c == "6.Ö2":
        return [_rung("NW1: Kaynak Odası Havalandırma", [_c("NO", "Hareket", "I0.0", sim.hareket_sensoru, "hareket_sensoru"), _b("TOF", "T#5s", f"ET={sim.kapama_et}ms", sim.hareket_sensoru or sim.havalandirma, sim.havalandirma), _coil("Havalandırma", "Q0.0", sim.havalandirma)])]
    if c == "6.Ö3":
        return [
            _rung("NW1: Yanma Süresi (500ms)", [_c("NO", "S1", "I0.0", sim.s1, "s1"), _c("NC", "Sönme.Q", "DB5.Q", sim.tp_sonme.q), _b("TP", "T#500ms", f"ET={sim.yanma_et}ms", sim.a, sim.a), _coil("A (1 Hz)", "Q0.0", sim.a)]),
            _rung("NW2: Sönme Süresi (500ms)", [_c("NC", "Yanma.Q", "DB4.Q", sim.tp_yanma.q), _b("TP", "T#500ms", f"ET={sim.sonme_et}ms", sim.tp_sonme.q, sim.tp_sonme.q), _coil("Sönme.Q", "DB5.Q", sim.tp_sonme.q)]),
        ]
    if c == "6.Ö4":
        return [
            _rung("NW1: Şebeke Kontaktörü (K1)", [_c("NO", "Start", "I0.0", sim.start, "start"), _c("NO", "Stop NC", "I0.1", sim.stop, "stop"), _c("NO", "F2 NC", "I0.2", sim.f2, "f2"), _b("SR", "Şebeke", "K1", sim.k1, sim.k1), _coil("K1 Şebeke", "Q0.0", sim.k1)]),
            _rung("NW2: Yıldız (K2) & Geçiş (5s)", [_c("NO", "K1", "Q0.0", sim.k1), _c("NC", "Geçiş.Q", "DB6.Q", sim.ton.q), _b("TON", "T#5s", f"ET={sim.gecis_et}ms", sim.k1, sim.k2), _coil("K2 Yıldız", "Q0.1", sim.k2)]),
            _rung("NW3: Üçgen Kontaktörü (K3)", [_c("NO", "K1", "Q0.0", sim.k1), _c("NO", "Geçiş.Q", "DB6.Q", sim.ton.q), _coil("K3 Üçgen", "Q0.2", sim.k3)]),
        ]
    if c == "6.Ö5":
        return [
            _rung("NW1: Motor", [_c("NO", "A Butonu", "I0.0", sim.a, "a"), _coil("Motor", "Q0.0", sim.motor)]),
            _rung("NW2: Toplam Süre (10s)", [_c("NO", "Motor", "Q0.0", sim.motor), _b("TONR", f"R={int(sim.reset_in)} | 10s", f"ET={sim.sure_et}ms", sim.motor, sim.lamba), _coil("Lamba", "Q0.1", sim.lamba)]),
        ]

    # --- Bölüm 7 ---
    if c == "7.F1":
        return [_rung("NW1: CTU Yukarı Sayıcı", [_c("NO", "Yukarı", "I0.0", sim.yukari, "yukari"), _b("CTU", f"PV=3 | R={int(sim.reset_in)}", f"CV={sim.cv}", sim.yukari, sim.lamba1), _coil("Lamba1", "Q0.0", sim.lamba1)])]
    if c == "7.F2":
        return [_rung("NW1: CTD Aşağı Sayıcı", [_c("NO", "Aşağı", "I0.3", sim.asagi, "asagi"), _b("CTD", f"PV=3 | LD={int(sim.yukle)}", f"CV={sim.cv}", sim.asagi, sim.lamba), _coil("Lamba", "Q0.5", sim.lamba)])]
    if c == "7.F3":
        return [
            _rung("NW1: CTUD Yukarı-Aşağı Sayıcı", [_par([_c("NO", "Yukarı", "I0.2", sim.yukari, "yukari")], [_c("NO", "Aşağı", "I0.3", sim.asagi, "asagi")]), _b("CTUD", "PV=4", f"CV={sim.cv}", sim.yukari or sim.asagi, sim.lamba), _coil("Lamba (QU)", "Q0.5", sim.lamba)]),
            _rung("NW2: Aşağı Çıkış (QD)", [_c("NO", "S1.QD", "CV<=0", sim.lamba2), _coil("Lamba2 (QD)", "Q0.6", sim.lamba2)]),
        ]
    if c == "7.Ö1":
        return [_rung("NW1: 5 Basış -> 10s Lamba", [_c("NO", "Buton", "I0.0", sim.buton, "buton"), _b("CTU", "PV=5", f"CV={sim.cv}", sim.buton, sim.ctu.q), _b("TOF", "T#10s", f"ET={sim.tof_et}ms", sim.lamba, sim.lamba), _coil("Lamba", "Q0.0", sim.lamba)])]
    if c == "7.Ö2":
        return [
            _rung("NW1: Paket Taşıma", [_c("P", "Paket_al", "I0.0", sim.paket_al, "paket_al"), _c("NC", "C2.Q (Boş)", "Q0.1", sim.lamba), _b("SR", "R1=P(I0.2)", "Q0.0", sim.tasima_sistemi, sim.tasima_sistemi), _coil("Taşıma", "Q0.0", sim.tasima_sistemi)]),
            _rung("NW2: Depo Sayacı (20 Paket)", [_c("NO", "Sensör", "I0.2", sim.paket_tasindi, "paket_tasindi"), _b("CTD", f"PV=20 | LD={int(sim.reset_in)}", f"Kalan={sim.kalan}", sim.paket_tasindi, sim.lamba), _coil("Depo Boş", "Q0.1", sim.lamba)]),
        ]
    if c == "7.Ö3":
        return [
            _rung("NW1: Kişi Sayacı (0..10)", [_par([_c("NO", "Giren", "I0.1", sim.sensor1, "sensor1")], [_c("NO", "Çıkan", "I0.2", sim.sensor2, "sensor2")]), _b("CTUD", "PV=10", f"Kişi={sim.cv}", sim.sensor1 or sim.sensor2, sim.on_kisi), _coil("On_kişi", "M0.2", sim.on_kisi)]),
            _rung("NW2: Asansör Hareketi", [_c("NC", "On_kişi", "M0.2", sim.on_kisi), _c("NC", "Sıfır_kişi", "M0.3", sim.sifir_kisi), _c("NO", "Start", "I0.0", sim.start, "start"), _coil("Motor", "Q0.0", sim.motor, "(S)")]),
            _rung("NW3: Güvenlik Durdurma (0 veya >=10 Kişi)", [_par([_c("NO", "On_kişi", "M0.2", sim.on_kisi)], [_c("NO", "Sıfır_kişi", "M0.3", sim.sifir_kisi)]), _coil("Motor", "Q0.0", sim.on_kisi or sim.sifir_kisi, "(R)")]),
        ]
    if c == "7.Ö4":
        return [
            _rung("NW1: İtme Silindiri", [_c("NO", "Sensör", "I0.0", sim.sensor, "sensor"), _c("NO", "İtme İç.", "I0.1", sim.itme_ic, "itme_ic"), _b("SR", "R1=I0.2", "Q0.0", sim.itme_sil, sim.itme_sil), _coil("İtme Dışarı", "Q0.0", sim.itme_sil)]),
            _rung("NW2: Parça Sayma (5)", [_c("NO", "İtme Dış.", "I0.2", sim.itme_dis, "itme_dis"), _b("CTU", "PV=5", f"CV={sim.parca_sayisi}", sim.itme_dis, sim.ctu.q), _coil("Grup Hazır", "DB9.Q", sim.ctu.q)]),
            _rung("NW3: Gruplama Silindiri", [_c("NO", "DB9.Q", "CV>=5", sim.ctu.q), _c("NO", "İtme İç.", "I0.1", sim.itme_ic, "itme_ic"), _c("NO", "Grup İç.", "I0.3", sim.grup_ic, "grup_ic"), _coil("Gruplama", "Q0.1", sim.grup_sil)]),
        ]
    if c == "7.Ö5":
        return [
            _rung("NW1: Sistem Lambası & Sayaç (3)", [_c("NO", "Start", "I0.0", sim.start, "start"), _b("CTU", "PV=3", f"CV={sim.yikama_cv}", sim.sandik_asagida, sim.ctu.q), _coil("Lamba", "Q0.2", sim.lamba)]),
            _rung("NW2: Sandık Aşağı / 3s Bekleme", [_c("NO", "Yukarıda", "I0.2", sim.sandik_yukarida, "sandik_yukarida"), _c("NO", "Lamba", "Q0.2", sim.lamba), _b("TON", "T#3s", f"ET={sim.bekleme_et}ms", sim.sandik_asagida, sim.ton.q), _coil("Aşağıya", "Q0.0", sim.sandik_asagiya)]),
            _rung("NW3: Sandık Yukarıya", [_c("NO", "Bekleme.Q", "DB1.Q", sim.ton.q), _c("NC", "Yukarıda", "I0.2", sim.sandik_yukarida, "sandik_yukarida"), _coil("Yukarıya", "Q0.1", sim.sandik_yukariya)]),
        ]
    if c == "7.Ö6":
        return [
            _rung("NW1: Paket Yok & Sayıcı (5)", [_c("NO", "Aç/Kapa", "I0.0", sim.ac_kapa, "ac_kapa"), _c("NO", "Sayma", "I0.4", sim.sayma_sensoru, "sayma_sensoru"), _b("CTU", "PV=5", f"CV={sim.cv}", sim.sayma_sensoru, sim.ctu.q), _coil("Paket Yok", "Q0.2", sim.paket_yok)]),
            _rung("NW2: Bant Motoru", [_c("NO", "Aç/Kapa", "I0.0", sim.ac_kapa, "ac_kapa"), _c("NO", "Stop NC", "I0.1", sim.stop, "stop"), _c("NC", "Arıza", "I0.3", sim.ariza_sensoru, "ariza_sensoru"), _coil("Bant Motoru", "Q0.0", sim.bant_motoru)]),
            _rung("NW3: 5s Paket Değiştirme Uyarısı", [_c("NO", "Aç/Kapa", "I0.0", sim.ac_kapa, "ac_kapa"), _c("NO", "Paket Var", "I0.2", sim.paket_yerinde, "paket_yerinde"), _c("NO", "CV>=5", "DB1.Q", sim.ctu.q), _b("TON", "T#5s", f"ET={sim.sure_et}ms", sim.ctu.q and sim.paket_yerinde, sim.ariza_uyari), _coil("Uyarı", "Q0.1", sim.ariza_uyari)]),
        ]

    # --- Bölüm 8 ---
    if c == "8.F1":
        return [_rung("NW1: MOVE Fonksiyonu", [_c("NO", "Buton1", "M0.0", sim.buton1, "buton1"), _b("MOVE", f"IN={sim.in_val}", f"MW102={sim.deger2}", sim.buton1, sim.lamba1), _coil("Lamba1", "Q0.0", sim.lamba1)])]
    if c == "8.F2":
        return [
            _rung("NW1: Eşit / Eşit Değil", [_b("CMP ==", f"{sim.sayi1} == 5", "Int", True, sim.eq), _coil("==", "Q0.0", sim.eq), _b("CMP <>", f"{sim.sayi1} <> 5", "Int", True, sim.ne), _coil("<>", "Q0.1", sim.ne)]),
            _rung("NW2: Büyük / Küçük", [_b("CMP >=", f"{sim.sayi1} >= 5", "Int", True, sim.ge), _coil(">=", "Q0.3", sim.ge), _b("CMP <=", f"{sim.sayi1} <= 5", "Int", True, sim.le), _coil("<=", "Q0.5", sim.le)]),
        ]
    if c == "8.F3":
        return [
            _rung("NW1: IN_RANGE [0..100]", [_b("IN_RANGE", "0..100", f"VAL={sim.sayi1}", True, sim.in_r), _coil("İçeride", "Q0.0", sim.in_r)]),
            _rung("NW2: OUT_RANGE [0..100]", [_b("OUT_RANGE", "0..100", f"VAL={sim.sayi1}", True, sim.out_r), _coil("Dışarıda", "Q0.1", sim.out_r)]),
        ]
    if c == "8.Ö1":
        return [
            _rung("NW1: Süre Seçimi (MOVE)", [_c("NO", "Aç/Kapa", "I0.0", sim.ac_kapa, "ac_kapa"), _par([_c("NO", "10s", "I0.1", sim.konum1, "konum1")], [_c("NO", "20s", "I0.2", sim.konum2, "konum2")], [_c("NO", "30s", "I0.3", sim.konum3, "konum3")]), _b("MOVE", "MD50", f"PT={sim.sure}ms", sim.ac_kapa, sim.sure > 0)]),
            _rung("NW2: Alarm Zamanlayıcısı", [_c("NO", "Aç/Kapa", "I0.0", sim.ac_kapa, "ac_kapa"), _b("TON", f"PT={sim.sure}ms", f"ET={sim.et}ms", sim.ac_kapa, sim.zil), _coil("Zil", "Q0.0", sim.zil)]),
        ]
    if c == "8.Ö2":
        return [
            _rung("NW1 (a): >= 10 AND <= 20", [_b("CMP >=", f"IW0={sim.giris_kanali}", ">= 10", True, sim.giris_kanali >= 10), _b("CMP <=", f"IW0={sim.giris_kanali}", "<= 20", True, sim.giris_kanali <= 20), _coil("Lamba (a)", "Q0.0", sim.lamba_a)]),
            _rung("NW2 (b): IN_RANGE", [_b("IN_RANGE", "10..20", f"IW0={sim.giris_kanali}", True, sim.lamba_b), _coil("Lamba (b)", "Q0.0", sim.lamba_b)]),
        ]
    if c == "8.Ö3":
        return [
            _rung("NW1: Araç Sayacı (0..100)", [_par([_c("NO", "Giriş", "I0.0", sim.giris, "giris")], [_c("NO", "Çıkış", "I0.1", sim.cikis, "cikis")]), _b("CTUD", "PV=100", f"CV={sim.arac_sayisi}", sim.giris or sim.cikis, sim.tam_dolu), _coil("Tam Dolu", "Q0.4", sim.tam_dolu)]),
            _rung("NW2: Doluluk Seviyeleri", [_b("CMP >=50", f"CV={sim.arac_sayisi}", "Yarı Dolu", True, sim.yari_dolu), _coil("Yarı Dolu", "Q0.2", sim.yari_dolu), _b("CMP >=90", f"CV={sim.arac_sayisi}", "%90 Dolu", True, sim.yuzde90), _coil("%90 Dolu", "Q0.3", sim.yuzde90)]),
        ]
    if c == "8.Ö4":
        return [
            _rung("NW1: Başlat/Durdur & 14s TON", [_c("NO", "Başlat", "I0.0", sim.baslatma, "baslatma"), _b("SR", "R1=I0.1", "M0.0", sim.tag1, sim.tag1), _b("TON", "T#14s", f"ET={sim.sure}ms", sim.tag1, sim.ton.q)]),
            _rung("NW2: Motor 1 (0..6s) & Motor 2 (6..14s)", [_c("NO", "Tag_1", "M0.0", sim.tag1), _b("CMP <6s", f"{sim.sure}ms", "Motor1", sim.tag1, sim.motor1), _coil("Motor 1", "Q0.0", sim.motor1), _b("6s..14s", f"{sim.sure}ms", "Motor2", sim.tag1, sim.motor2), _coil("Motor 2", "Q0.1", sim.motor2)]),
        ]
    if c == "8.Ö5":
        return [
            _rung("NW1: 64s Döngü Zamanlayıcısı", [_c("NC", "Z1.Q", "DB1.Q", sim.z1.q), _b("TON", "T#64s", f"ET={sim.sure}ms", not sim.z1.q, sim.z1.q)]),
            _rung("NW2: Yol 1 (Yeşil / Sarı / Kırmızı)", [_b("<=32s", "Yol 1", "Yeşil", True, sim.yesil1), _coil("Yeşil 1", "Q0.2", sim.yesil1), _b(">36s", "Yol 1", "Kırmızı", True, sim.kirmizi1), _coil("Kırmızı 1", "Q0.0", sim.kirmizi1)]),
            _rung("NW3: Yol 2 (Kırmızı / Sarı / Yeşil)", [_b("40..56s", "Yol 2", "Yeşil", True, sim.yesil2), _coil("Yeşil 2", "Q0.5", sim.yesil2), _b("<=40|>60", "Yol 2", "Kırmızı", True, sim.kirmizi2), _coil("Kırmızı 2", "Q0.3", sim.kirmizi2)]),
        ]

    # --- Bölüm 9, 10, 11 ---
    if c == "9.Ö1":
        return [
            _rung("NW1: Piston Hareketi", [_c("NO", "Dışarı", "I0.0", sim.disari_buton, "disari_buton"), _coil("Dışarı Röle", "Q0.0", sim.disari_role), _c("NO", "İçeri", "I0.1", sim.iceri_buton, "iceri_buton"), _coil("İçeri Röle", "Q0.1", sim.iceri_role)]),
            _rung("NW2-3: Süre Ölçümü & Hız (DIV)", [_c("N", "İçeride", "I0.2", sim.piston_iceride, "piston_iceride"), _b("TP", "1000s", f"ET={sim.zaman_et}ms", sim.tp.q, sim.tp.q), _c("P", "Dışarıda", "I0.3", sim.piston_disarida, "piston_disarida"), _b("DIV", "100000/ET", f"{sim.hiz} mm/s", sim.hiz > 0, sim.hiz > 0)]),
        ]
    if c == "9.Ö5":
        return [
            _rung("NW1: Reset / Set / Karşılaştırma", [_par([_c("NO", "Reset", "I0.2", sim.reset_btn, "reset_btn")], [_c("NO", "Set", "I0.3", sim.set_btn, "set_btn")]), _b("CMP >=100", f"MD104={sim.sayici:.1f}", "Real", True, sim.cikis), _coil("Çıkış", "Q0.0", sim.cikis)]),
            _rung("NW2: İleri (+10) / Geri (-5)", [_c("P", "İleri +10", "I0.0", sim.ileri_say, "ileri_say"), _b("ADD", "+10.0", f"={sim.sayici:.1f}", sim.ileri_say, sim.ileri_say), _c("P", "Geri -5", "I0.1", sim.geri_say, "geri_say"), _b("SUB", "-5.0", f"={sim.sayici:.1f}", sim.geri_say, sim.geri_say)]),
        ]
    if c == "10.Ö1":
        return [_rung("NW1: NORM_X -> SCALE_X (0..500 °C)", [_b("NORM_X", "0..27648", f"IW64={sim.sensor} -> {sim.tag1:.3f}", True, True), _b("SCALE_X", "0..500°C", f"MD100={sim.sicaklik:.1f}°C", True, True)])]
    if c == "11.Ö1":
        return [
            _rung("NW1: Analog Giriş Okuma", [_b("MOVE", f"IW64={sim.analog_giris}", f"MW0={sim.okunan_deger}", True, True)]),
            _rung("NW2: Analog Çıkış Yazma", [_b("MOVE", f"MW2={sim.verilen_deger}", f"QW80={sim.analog_cikis} ({sim.cikis_volt}V)", True, True)]),
        ]
    if c == "11.Ö2":
        return [
            _rung("NW1-2: Çalıştır & 10 Hz Saat", [_c("NO", "Başla", "I0.0", sim.basla, "basla"), _b("SR", "R1=Dur", "M0.0", sim.calisiyor, sim.calisiyor), _b("TON", "100ms (10Hz)", f"ET={sim.z1.et_ms}ms", sim.calisiyor, sim.calisiyor)]),
            _rung("NW3-4: CTUD (0..100) -> Analog QW80", [_b("CTUD", "PV=100", f"CV={sim.sayici_icerigi}", sim.calisiyor, sim.sayma_tamam), _b("MUL/ROUND", "×276.48", f"QW80={sim.analog_cikis} ({sim.volt}V)", sim.calisiyor, sim.analog_cikis > 0)]),
        ]
    if c == "11.Ö3":
        return [
            _rung("NW1: Yüksek (>=22118) & Düşük (<=5530)", [_b("CMP >=22118", f"IW64={sim.seviye}", "%80+", True, sim.yuksek), _coil("Yüksek", "Q0.0", sim.yuksek), _b("CMP <=5530", f"IW64={sim.seviye}", "%20-", True, sim.dusuk), _coil("Düşük", "Q0.1", sim.dusuk)]),
            _rung("NW2: Normal Seviye", [_c("NC", "Yüksek", "Q0.0", sim.yuksek), _c("NC", "Düşük", "Q0.1", sim.dusuk), _coil("Normal", "Q0.2", sim.normal)]),
        ]
    if c == "11.Ö4":
        return [_rung("NW1: 0..27648 -> 0..100 °C", [_b("NORM_X", "0..27648", f"IW64={sim.sensor}", True, True), _b("SCALE_X", "0..100°C", f"MW100={sim.m3}°C", True, True)])]

    # --- Bölüm 12 ---
    if c == "12.Ö1":
        return [_rung("NW1: (S1 & S2 & ~S3 & ~S4) OR (~S1 & ~S2 & S3 & S4)", [_par(
            [_c("NO", "S1", "I0.0", sim.s1, "s1"), _c("NO", "S2", "I0.1", sim.s2, "s2"), _c("NC", "S3", "I0.2", sim.s3, "s3"), _c("NC", "S4", "I0.3", sim.s4, "s4")],
            [_c("NC", "S1", "I0.0", sim.s1, "s1"), _c("NC", "S2", "I0.1", sim.s2, "s2"), _c("NO", "S3", "I0.2", sim.s3, "s3"), _c("NO", "S4", "I0.3", sim.s4, "s4")],
        ), _coil("Lamba", "Q0.0", sim.l)])]
    if c == "12.Ö2":
        return [_rung("NW1: 3 Butondan Tam 2'si", [_par(
            [_c("NO", "B1", "I0.0", sim.b1, "b1"), _c("NO", "B2", "I0.1", sim.b2, "b2"), _c("NC", "B3", "I0.2", sim.b3, "b3")],
            [_c("NO", "B1", "I0.0", sim.b1, "b1"), _c("NC", "B2", "I0.1", sim.b2, "b2"), _c("NO", "B3", "I0.2", sim.b3, "b3")],
            [_c("NC", "B1", "I0.0", sim.b1, "b1"), _c("NO", "B2", "I0.1", sim.b2, "b2"), _c("NO", "B3", "I0.2", sim.b3, "b3")],
        ), _coil("Pres", "Q0.0", sim.p)])]
    if c == "12.Ö3":
        return [_rung("NW1: Hırsız Alarmı", [_c("NO", "Aç/Kapa", "I0.0", sim.acma_kapama, "acma_kapama"), _par([_c("NO", "Sensör 1", "I0.1", sim.sensor1, "sensor1")], [_c("NO", "Sensör 2", "I0.2", sim.sensor2, "sensor2")]), _coil("Alarm", "Q0.0", sim.alarm)])]
    if c == "12.Ö4":
        return [_rung("NW1: 3 Anahtar XOR", [_par(
            [_c("NO", "S1", "I0.0", sim.s1, "s1"), _c("NC", "S2", "I0.1", sim.s2, "s2"), _c("NC", "S3", "I0.2", sim.s3, "s3")],
            [_c("NC", "S1", "I0.0", sim.s1, "s1"), _c("NO", "S2", "I0.1", sim.s2, "s2"), _c("NC", "S3", "I0.2", sim.s3, "s3")],
            [_c("NC", "S1", "I0.0", sim.s1, "s1"), _c("NC", "S2", "I0.1", sim.s2, "s2"), _c("NO", "S3", "I0.2", sim.s3, "s3")],
            [_c("NO", "S1", "I0.0", sim.s1, "s1"), _c("NO", "S2", "I0.1", sim.s2, "s2"), _c("NO", "S3", "I0.2", sim.s3, "s3")],
        ), _coil("Lamba", "Q0.0", sim.l)])]
    if c == "12.Ö5":
        return [
            _rung("NW1: 0 Pompa Kapalı", [_c("NC", "P1", "I0.0", sim.sinyal1, "sinyal1"), _c("NC", "P2", "I0.1", sim.sinyal2, "sinyal2"), _c("NC", "P3", "I0.2", sim.sinyal3, "sinyal3"), _coil("Lamba 1 (0)", "Q0.0", sim.lamba1)]),
            _rung("NW2: 1 veya 2 Pompa", [_b("COUNT", "Aktif Pompa", f"n={int(sim.sinyal1)+int(sim.sinyal2)+int(sim.sinyal3)}", True, sim.lamba2), _coil("Lamba 2 (1)", "Q0.1", sim.lamba2), _b("COUNT", "Aktif=2", "2 Pompa", True, sim.lamba3), _coil("Lamba 3 (2)", "Q0.2", sim.lamba3)]),
            _rung("NW3: Tüm Pompalar", [_c("NO", "P1", "I0.0", sim.sinyal1, "sinyal1"), _c("NO", "P2", "I0.1", sim.sinyal2, "sinyal2"), _c("NO", "P3", "I0.2", sim.sinyal3, "sinyal3"), _coil("Lamba 4 (3)", "Q0.3", sim.lamba4)]),
        ]
    if c == "12.Ö6":
        cnt = int(sim.h1) + int(sim.h2) + int(sim.h3) + int(sim.h4)
        return [
            _rung("NW1: Havalandırma Sayısı -> Kırmızı / Yeşil", [_b("COUNT", "H1..H4", f"Aktif={cnt}", True, sim.kirmizi), _coil("Kırmızı (0-1)", "Q0.0", sim.kirmizi), _b("COUNT >=3", f"Aktif={cnt}", "Yeterli", True, sim.yesil), _coil("Yeşil (3-4)", "Q0.2", sim.yesil)]),
            _rung("NW2: Sarı Lamba (S = ~K & ~Y)", [_c("NC", "Kırmızı", "Q0.0", sim.kirmizi), _c("NC", "Yeşil", "Q0.2", sim.yesil), _coil("Sarı (2)", "Q0.1", sim.sari)]),
        ]
    if c == "12.Ö7":
        return [
            _rung("NW1: Emniyet Valfi & Soğuk Su", [_c("NO", "Basınç Yük.", "I0.0", sim.by, "by"), _coil("Emniyet V.", "Q0.1", sim.emniyet), _c("NO", "Sıcaklık Y.", "I0.2", sim.sy, "sy"), _coil("Soğuk Su", "Q0.2", sim.soguk_su)]),
            _rung("NW2: Isıtıcı (H)", [_par([_c("NO", "Sıcaklık D.", "I0.3", sim.sd, "sd")], [_c("NO", "Basınç D.", "I0.1", sim.bd, "bd"), _c("NC", "Sıcaklık Y.", "I0.2", sim.sy, "sy"), _c("NC", "Sıcaklık D.", "I0.3", sim.sd, "sd")]), _coil("Isıtıcı", "Q0.3", sim.isitici)]),
            _rung("NW3: Karıştırıcı Motoru (KM)", [_par([_c("NO", "Soğuk Su", "Q0.2", sim.soguk_su)], [_c("NO", "Isıtıcı", "Q0.3", sim.isitici)]), _coil("Karıştırıcı", "Q0.0", sim.karistirici)]),
        ]
    if c == "12.Ö8":
        return [
            _rung("NW3: Bant 3 (Ana Bant)", [_c("NO", "Bant3 Sw", "I0.2", sim.b3_sw, "b3_sw"), _c("NO", "Kamyon", "I0.6", sim.kamyon, "kamyon"), _c("NO", "T1 NC", "I0.3", sim.t1, "t1"), _c("NO", "T2 NC", "I0.4", sim.t2, "t2"), _c("NO", "T3 NC", "I0.5", sim.t3, "t3"), _coil("Bant 3", "Q0.2", sim.b3_m)]),
            _rung("NW1: Bant 1", [_c("NO", "Bant1 Sw", "I0.0", sim.b1_sw, "b1_sw"), _c("NC", "Bant 2", "Q0.1", sim.b2_m), _c("NO", "Bant 3", "Q0.2", sim.b3_m), _coil("Bant 1", "Q0.0", sim.b1_m)]),
            _rung("NW2: Bant 2", [_c("NO", "Bant2 Sw", "I0.1", sim.b2_sw, "b2_sw"), _c("NC", "Bant 1", "Q0.0", sim.b1_m), _c("NO", "Bant 3", "Q0.2", sim.b3_m), _coil("Bant 2", "Q0.1", sim.b2_m)]),
        ]
    if c == "12.Ö9":
        return [
            _rung("NW1 (a): SR Flip-Flop (R1 Baskın)", [_c("NO", "Başlat", "I0.0", sim.baslatma, "baslatma"), _b("SR", f"R1={int(sim.durdurma)}", "Q0.0", sim.baslatma, sim.motor_a), _coil("Motor (a)", "Q0.0", sim.motor_a)]),
            _rung("NW2 (b): Mühürleme Devresi", [_par([_c("NO", "Başlat", "I0.0", sim.baslatma, "baslatma")], [_c("NO", "Motor", "Q0.0", sim.motor_b)]), _c("NC", "Durdur", "I0.1", sim.durdurma, "durdurma"), _coil("Motor (b)", "Q0.0", sim.motor_b)]),
        ]
    if c == "12.Ö10":
        return [
            _rung("NW1: Tank 1 Pompası — P1 (3 kW)", [_c("NO", "S2 Boş", "I0.1", sim.s2, "s2"), _c("NC", "S1 Dolu", "I0.0", sim.s1, "s1"), _b("SR", "R1=S1|(P2&P3)", "R1:S1" if sim.s1 else ("R1:10kW" if (sim.p2 and sim.p3) else ("Q=1" if sim.p1 else "Q=0")), sim.s2 or sim.p1, sim.p1), _coil("P1 (3kW)", "Q0.0", sim.p1)]),
            _rung("NW2: Tank 2 Pompası — P2 (2 kW)", [_c("NO", "S4 Boş", "I0.3", sim.s4, "s4"), _c("NC", "S3 Dolu", "I0.2", sim.s3, "s3"), _b("SR", "R1=S3|(P1&P3)", "R1:S3" if sim.s3 else ("R1:10kW" if (sim.p1 and sim.p3) else ("Q=1" if sim.p2 else "Q=0")), sim.s4 or sim.p2, sim.p2), _coil("P2 (2kW)", "Q0.1", sim.p2)]),
            _rung("NW3: Tank 3 Pompası — P3 (7 kW)", [_c("NO", "S6 Boş", "I0.5", sim.s6, "s6"), _c("NC", "S5 Dolu", "I0.4", sim.s5, "s5"), _b("SR", "R1=S5|P1P2|P4", "R1:S5" if sim.s5 else ("R1:10kW" if ((sim.p1 and sim.p2) or sim.p4) else ("Q=1" if sim.p3 else "Q=0")), sim.s6 or sim.p3, sim.p3), _coil("P3 (7kW)", "Q0.2", sim.p3)]),
            _rung("NW4: Tank 4 Pompası — P4 (5 kW)", [_c("NO", "S8 Boş", "I0.7", sim.s8, "s8"), _c("NC", "S7 Dolu", "I0.6", sim.s7, "s7"), _b("SR", "R1=S7|P3", "R1:S7" if sim.s7 else ("R1:10kW" if sim.p3 else ("Q=1" if sim.p4 else "Q=0")), sim.s8 or sim.p4, sim.p4), _coil("P4 (5kW)", "Q0.3", sim.p4)]),
        ]
    if c == "12.Ö11":
        return [
            _rung("NW1: Pres Aşağı", [_c("NO", "Start", "I0.0", sim.start, "start"), _c("NO", "Yukarıda", "I0.1", sim.yukarida, "yukarida"), _b("SR", "R1=Bekl.Q", "Q0.1", sim.asagiya, sim.asagiya), _coil("Aşağıya", "Q0.1", sim.asagiya)]),
            _rung("NW2-3: 3s Bekleme & Yukarı", [_c("NO", "Aşağıda", "I0.2", sim.asagida, "asagida"), _b("TON", "T#3s", f"ET={sim.bekleme_et}ms", sim.asagida, sim.ton.q), _b("SR", "R1=I0.1", "Q0.0", sim.yukariya, sim.yukariya), _coil("Yukarıya", "Q0.0", sim.yukariya)]),
        ]
    if c == "12.Ö12":
        return [
            _rung("NW1: 5s Periyot Zamanlayıcı & Sayaç (5)", [_c("NO", "Aç/Kapa", "I0.0", sim.acma_kapama, "acma_kapama"), _c("NC", "Sayıcı.Q", "CV>=5", sim.ctu.q), _b("TON", "T#5s", f"ET={sim.sure_et}ms", sim.acma_kapama and not sim.ctu.q, sim.ton.q), _b("CTU", "PV=5", f"CV={sim.calisma_sayisi}", sim.calisma_sayisi > 0, sim.ctu.q)]),
            _rung("NW2: Motor (3s Çalış / 2s Dur)", [_c("NO", "Aç/Kapa", "I0.0", sim.acma_kapama, "acma_kapama"), _c("NC", "Sayıcı.Q", "CV>=5", sim.ctu.q), _b("CMP <3s", f"ET={sim.sure_et}ms", "Time", True, sim.sure_et < 3000), _coil("Motor", "Q0.0", sim.motor)]),
        ]
    if c == "12.Ö13":
        return [
            _rung("NW1: Şebeke & Reset (Stop/AA NC)", [_c("NO", "Start", "I0.0", sim.start, "start"), _c("NO", "Stop NC", "I0.1", sim.stop, "stop"), _c("NO", "AA NC", "I0.2", sim.asiri_akim, "asiri_akim"), _coil("Şebeke", "Q0.0", sim.sebeke, "(S)")]),
            _rung("NW2: Direnç Kademeleri (5s / 10s / 15s)", [_c("NO", "Şebeke", "Q0.0", sim.sebeke), _b("TON", "T#15s", f"ET={sim.sure_et}ms", sim.sebeke, sim.r3), _coil("R1 (5s)", "Q0.1", sim.r1), _coil("R2 (10s)", "Q0.2", sim.r2), _coil("R3 (15s)", "Q0.3", sim.r3)]),
        ]
    if c == "12.Ö14":
        return [
            _rung("NW1: Kalkış (B3->3s->B2->6s->B1) & Duruş", [_c("NO", "Start", "I0.1", sim.start, "start"), _c("NO", "Acil NC", "I0.0", sim.acil_stop, "acil_stop"), _c("NO", "Stop NC", "I0.2", sim.stop, "stop"), _b("SEQ", "3s / 5s", f"Dur={int(sim.dur_bit)}", sim.m3 or sim.dur_bit, sim.m3)]),
            _rung("NW2: Termik Korumalı Çıkışlar", [_c("NO", "T3 NC", "I0.5", sim.t3, "t3"), _coil("Bant 3", "Q0.2", sim.m3), _c("NO", "T2 NC", "I0.4", sim.t2, "t2"), _coil("Bant 2", "Q0.1", sim.m2), _c("NO", "T1 NC", "I0.3", sim.t1, "t1"), _coil("Bant 1", "Q0.0", sim.m1)]),
        ]
    if c == "12.Ö15":
        return [
            _rung("NW1: Kapı Açma (S1)", [_c("NO", "Açma S1", "I0.0", sim.acma, "acma"), _c("NC", "Açık S4", "I0.3", sim.kapi_acik, "kapi_acik"), _c("NC", "Dur S3", "I0.2", sim.dur, "dur"), _coil("Kapı Aç", "Q0.0", sim.kapi_ac)]),
            _rung("NW2: Kapı Kapama (S2 / 6s) & Optik Engel", [_par([_c("NO", "Kapama S2", "I0.1", sim.kapama, "kapama")], [_b("TON 6s", "S4 Açık", f"ET={sim.sure_et}ms", sim.kapi_acik, sim.ton.q)]), _b("SR", "R1=S5|S3|S1", "M0.0", sim.kapama_hafiza, sim.kapama_hafiza), _c("NC", "Optik Engel", "I0.5", sim.optik, "optik"), _coil("Kapı Kapa", "Q0.1", sim.kapi_kapa)]),
        ]
    if c == "12.Ö16":
        return [
            _rung("NW1-2: Sayıcı (5) & Bant Motoru", [_c("NO", "Start", "I0.0", sim.start, "start"), _c("NO", "Sayma", "I0.4", sim.sayma, "sayma"), _b("CTU", "PV=5", f"CV={sim.sayici_icerigi}", sim.sayma, sim.ctu.q), _c("NC", "Arıza", "I0.3", sim.ariza, "ariza"), _coil("Motor", "Q0.0", sim.motor)]),
            _rung("NW3: 5s Bekleme -> 0.5 Hz Flaşör", [_c("NO", "Paket Var", "I0.2", sim.paket_yerinde, "paket_yerinde"), _b("TON 5s", "Kaldırma", f"ET={sim.kald_et}ms", sim.ctu.q, sim.ton_5s.q), _b("TP 2s", "0.5 Hz", f"ET={sim.tp_2s.et_ms}ms", sim.ton_5s.q, sim.ariza_lambasi), _coil("Arıza Lambası", "Q0.1", sim.ariza_lambasi)]),
        ]
    if c == "12.Ö17":
        btn = sim.k1 or sim.k2 or sim.k3 or sim.k4 or sim.k5
        return [
            _rung("NW1-2: Kat Butonları -> 10s Normal Yanma", [_par([_c("NO", "Kat 1", "I0.0", sim.k1, "k1")], [_c("NO", "Kat 2", "I0.1", sim.k2, "k2")], [_c("NO", "Kat 3-5", "I0.2-4", sim.k3 or sim.k4 or sim.k5, "k3")]), _b("TP 10s", "Normal", f"ET={sim.normal_et}ms", btn or sim.tp_norm.q, sim.tp_norm.q), _coil("Kat 1..5", "Q0.0-4", sim.l1)]),
            _rung("NW3-4: 2s Sürekli Yanma / 1s Çift Basış Söndürme", [_c("NO", "Buton", "M0.0", btn), _b("TON 2s", "Sürekli", f"ET={sim.ton_2s.et_ms}ms", btn, sim.uzun_yanma), _b("CTU 2", "1s Kapat", f"CV={sim.sond_cv}", sim.tp_kap.q, False), _coil("Sürekli Mod", "M0.1", sim.uzun_yanma)]),
        ]
    if c == "12.Ö18":
        return [
            _rung("NW1-5: 5 Durumlu Asansör Sekansı", [_c("NO", "Start", "I0.0", sim.start, "start"), _c("NO", "Stop NC", "I0.1", sim.stop, "stop"), _b("FSM", f"Durum D{sim.durum}", f"Paket={sim.paket_cv}/5", True, sim.durum > 0), _b("TON 5s", "Üst Bekl.", f"ET={sim.bekle_et}ms", sim.kilit, sim.ton_5s.q)]),
            _rung("NW8: Çıkışlar", [_coil("Bant", "Q0.0", sim.bant), _coil("Yukarı", "Q0.1", sim.yukari), _coil("Aşağı", "Q0.2", sim.asagi), _coil("Fren", "Q0.3", sim.kilit), _coil("Sürme 1Hz", "Q0.4", sim.surme)]),
        ]
    if c == "12.Ö19":
        return [
            _rung("NW1: Motor Hafıza (SR)", [_c("NO", "Start", "I0.0", sim.start, "start"), _c("NO", "Stop NC", "I0.1", sim.stop, "stop"), _coil("Motor Hafıza", "M0.0", sim.motor_hafiza)]),
            _rung("NW2-3: 10Hz CTUD (0..100) -> Analog QW80", [_b("TP 100ms", "10 Hz", f"ET={sim.tp.et_ms}ms", True, sim.tp.q), _b("CTUD", "PV=100", f"CV={sim.sayici_int}", True, sim.sayici_int == 100), _b("MUL 276.48", "Analog", f"QW80={sim.analog_cikis} ({sim.volt}V)", sim.analog_cikis > 0, sim.analog_cikis > 0)]),
        ]
    if c == "12.Ö20":
        return [
            _rung("NW1-2: Doldurma Y1 (%50) -> Isıtıcı (5s) -> Y2 (%100)", [_c("NO", "Start", "I0.0", sim.start, "start"), _coil("Y1 Doldur", "Q0.0", sim.y1), _b("TP 5s", "Isıtıcı", f"ET={sim.tp_h.et_ms}ms", sim.isitici, sim.isitici), _coil("Isıtıcı H", "Q0.3", sim.isitici), _coil("Y2 Doldur", "Q0.1", sim.y2)]),
            _rung("NW4: Karıştırıcı 10s Rampa -> Boşaltma Y3", [_c("NO", "Tam Dolu", "M0.1", sim.tam_dolu), _b("TP 10s", "Rampa", f"QW80={sim.karistirici}", sim.karistirici > 0, sim.karistirici > 0), _coil("Y3 Boşalt", "Q0.2", sim.y3)]),
        ]

    # Genel otomatik Ladder (Bölüm 9 & 10 fonksiyon tanıtım blokları için)
    nodes: List[dict] = []
    for t in sim.inputs:
        if t.kind == "bool":
            nodes.append(_c("NC" if t.is_nc else "NO", t.label, t.addr.lstrip("%"), bool(getattr(sim, t.key)), t.key))
    out_summary = ", ".join(f"{t.key}={_fmt_val(getattr(sim, t.key))}" for t in sim.outputs[:3])
    en_act = all(bool(getattr(sim, t.key)) for t in sim.inputs if t.kind == "bool") if any(t.kind == "bool" for t in sim.inputs) else True
    nodes.append(_b(sim.code, sim.title.split(":")[0][:18], out_summary[:34], en_act, en_act))
    for t in sim.outputs:
        if t.kind == "bool":
            nodes.append(_coil(t.label, t.addr.lstrip("%"), bool(getattr(sim, t.key))))
    return [_rung(f"NW1: {sim.title}", nodes)]


class PlantEngine:
    """Fiziksel animasyon durumunu ve isteğe bağlı 'Otomatik Sensör' geri beslemesini yönetir."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.pos: float = 0.0        # 0..100 (pres, kapı, piston, asansör, sandık)
        self.pos2: float = 0.0       # 0..100 (2. silindir)
        self.level: float = 0.0      # 0..100 (tank/kazan seviyesi)
        self.levels: List[float] = [50.0, 50.0, 50.0, 50.0]  # 4 tank (12.Ö10)
        self.rotor: float = 0.0      # 0..360 derece
        self.belt: float = 0.0       # 0..100 kayış fazı
        self.wave: List[float] = []  # Osiloskop geçmişi (son 80 nokta)
        self.pkg_timer: int = 0
        self.auto_plant: bool = True

    def update(self, sim: SimBase, dt_ms: int) -> None:
        c = sim.code
        dt_s = dt_ms / 1000.0
        auto = self.auto_plant

        # Döner parçalar / kayışlar (görsel animasyon)
        if c == "6.Ö2" and sim.havalandirma:
            self.rotor = (self.rotor + dt_s * 360) % 360
        elif c == "12.Ö6":
            cnt = int(sim.h1) + int(sim.h2) + int(sim.h3) + int(sim.h4)
            if cnt > 0:
                self.rotor = (self.rotor + dt_s * 120 * cnt) % 360
        elif c == "6.Ö4" and sim.k1:
            self.rotor = (self.rotor + dt_s * (420 if sim.k3 else 220)) % 360
        elif c == "6.Ö5" and sim.motor:
            self.rotor = (self.rotor + dt_s * 320) % 360
        elif c == "8.Ö4" and (sim.motor1 or sim.motor2):
            self.rotor = (self.rotor + dt_s * 320) % 360
        elif c == "9.Ö6":
            self.rotor = (self.rotor + dt_s * 240) % 360
        elif c == "12.Ö9" and (sim.motor_a or sim.motor_b):
            self.rotor = (self.rotor + dt_s * 320) % 360
        elif c == "12.Ö12" and sim.motor:
            self.rotor = (self.rotor + dt_s * 300) % 360
        elif c == "12.Ö13" and sim.sebeke:
            spd = 140 + 80 * int(sim.r1) + 80 * int(sim.r2) + 100 * int(sim.r3)
            self.rotor = (self.rotor + dt_s * spd) % 360
        elif c == "12.Ö19":
            if sim.analog_cikis > 0:
                self.rotor = (self.rotor + dt_s * 500 * (sim.analog_cikis / 27648.0)) % 360

        # Osiloskop geçmişi
        if c == "6.Ö3":
            self.wave.append(100.0 if sim.a else 0.0)
        elif c == "11.Ö2":
            self.wave.append((sim.analog_cikis / 27648.0) * 100.0)
        elif c == "12.Ö19":
            self.wave.append((sim.analog_cikis / 27648.0) * 100.0)
        if len(self.wave) > 90:
            self.wave = self.wave[-90:]

        # Hidrolik Pres (6.Ö1 ve 12.Ö11): pos 0=yukarıda, 100=aşağıda
        if c in ("6.Ö1", "12.Ö11"):
            down = sim.pres_asagi if c == "6.Ö1" else sim.asagiya
            up = sim.pres_yukari if c == "6.Ö1" else sim.yukariya
            if down:
                self.pos = min(100.0, self.pos + dt_s * 55.0)
            elif up:
                self.pos = max(0.0, self.pos - dt_s * 55.0)
            if auto:
                if c == "6.Ö1":
                    sim.pres_yukarida = self.pos <= 1.0
                    sim.pres_asagida = self.pos >= 99.0
                else:
                    sim.yukarida = self.pos <= 1.0
                    sim.asagida = self.pos >= 99.0

        # Sandık Yıkama (7.Ö5): pos 0=yukarıda, 100=havuz dibi
        elif c == "7.Ö5":
            if sim.sandik_asagiya:
                self.pos = min(100.0, self.pos + dt_s * 60.0)
            elif sim.sandik_yukariya:
                self.pos = max(0.0, self.pos - dt_s * 60.0)
            if auto:
                sim.sandik_yukarida = self.pos <= 1.0
                sim.sandik_asagida = self.pos >= 99.0

        # Depo 20 Paket (7.Ö2)
        elif c == "7.Ö2":
            if sim.tasima_sistemi:
                self.pos = min(100.0, self.pos + dt_s * 90.0)
                if auto and self.pos >= 99.0:
                    sim.paket_tasindi = True
            else:
                self.pos = max(0.0, self.pos - dt_s * 120.0)
                if auto and self.pos <= 5.0:
                    sim.paket_tasindi = False

        # Parça Gruplama (7.Ö4)
        elif c == "7.Ö4":
            self.belt = (self.belt + dt_s * 35.0) % 100.0
            if sim.itme_sil:
                self.pos = min(100.0, self.pos + dt_s * 100.0)
            else:
                self.pos = max(0.0, self.pos - dt_s * 100.0)
            if sim.grup_sil:
                self.pos2 = min(100.0, self.pos2 + dt_s * 90.0)
            else:
                self.pos2 = max(0.0, self.pos2 - dt_s * 90.0)
            if auto:
                sim.itme_ic = self.pos <= 2.0
                sim.itme_dis = self.pos >= 98.0
                sim.grup_ic = self.pos2 <= 2.0
                sim.grup_dis = self.pos2 >= 98.0

        # Ambalajlama Bantları (7.Ö6 & 12.Ö16)
        elif c in ("7.Ö6", "12.Ö16"):
            m_on = sim.bant_motoru if c == "7.Ö6" else sim.motor
            if m_on:
                self.belt = (self.belt + dt_s * 50.0) % 100.0
                if auto:
                    self.pkg_timer += dt_ms
                    if self.pkg_timer >= 900:
                        self.pkg_timer = 0
                        if c == "7.Ö6":
                            sim.sayma_sensoru = True
                        else:
                            sim.sayma = True
                    elif self.pkg_timer >= 200:
                        if c == "7.Ö6":
                            sim.sayma_sensoru = False
                        else:
                            sim.sayma = False

        # Konveyör Bantları (12.Ö8, 12.Ö14)
        elif c == "12.Ö8":
            if sim.b1_m or sim.b2_m or sim.b3_m:
                self.belt = (self.belt + dt_s * 45.0) % 100.0
        elif c == "12.Ö14":
            if sim.m1 or sim.m2 or sim.m3:
                self.belt = (self.belt + dt_s * 45.0) % 100.0

        # Piston Hızı (9.Ö1)
        elif c == "9.Ö1":
            if sim.disari_role:
                self.pos = min(100.0, self.pos + dt_s * 80.0)
            elif sim.iceri_role:
                self.pos = max(0.0, self.pos - dt_s * 80.0)
            if auto:
                sim.piston_iceride = self.pos <= 1.0
                sim.piston_disarida = self.pos >= 99.0

        # Fırın Kapısı (12.Ö15): pos 0=kapalı, 100=açık
        elif c == "12.Ö15":
            if sim.kapi_ac:
                self.pos = min(100.0, self.pos + dt_s * 45.0)
            elif sim.kapi_kapa:
                self.pos = max(0.0, self.pos - dt_s * 45.0)
            if auto:
                sim.kapi_kapali = self.pos <= 1.0
                sim.kapi_acik = self.pos >= 99.0

        # Asansör Yükleme (12.Ö18): pos 0=aşağıda, 100=yukarıda
        elif c == "12.Ö18":
            if sim.bant:
                self.belt = (self.belt + dt_s * 50.0) % 100.0
                if auto:
                    self.pkg_timer += dt_ms
                    if self.pkg_timer >= 900:
                        self.pkg_timer = 0
                        sim.sayma = True
                    elif self.pkg_timer >= 200:
                        sim.sayma = False
            if sim.yukari:
                self.pos = min(100.0, self.pos + dt_s * 45.0)
            elif sim.asagi:
                self.pos = max(0.0, self.pos - dt_s * 45.0)
            if auto:
                sim.asagida = self.pos <= 1.0
                sim.yukarida = self.pos >= 99.0

        # 4 Tank 10kW (12.Ö10)
        elif c == "12.Ö10":
            pumps = (sim.p1, sim.p2, sim.p3, sim.p4)
            empties = ["s2", "s4", "s6", "s8"]
            fulls = ["s1", "s3", "s5", "s7"]
            for i in range(4):
                if pumps[i]:
                    self.levels[i] = min(100.0, self.levels[i] + dt_s * 14.0)
                    if auto:
                        if self.levels[i] >= 25.0:
                            setattr(sim, empties[i], False)
                        if self.levels[i] >= 99.0:
                            setattr(sim, fulls[i], True)

        # Kazan Kontrol Sistemi (12.Ö20)
        elif c == "12.Ö20":
            if sim.y1 or sim.y2:
                self.level = min(100.0, self.level + dt_s * 22.0)
            elif sim.y3:
                self.level = max(0.0, self.level - dt_s * 28.0)
            if sim.karistirici > 0:
                self.rotor = (self.rotor + dt_s * 480 * (sim.karistirici / 27648.0)) % 360
            if auto:
                sim.seviye = int(round((self.level / 100.0) * 27648))
            else:
                self.level = (sim.seviye / 27648.0) * 100.0

    def to_dict(self) -> dict:
        return {
            "pos": round(self.pos, 1),
            "pos2": round(self.pos2, 1),
            "level": round(self.level, 1),
            "levels": [round(x, 1) for x in self.levels],
            "rotor": round(self.rotor, 1),
            "belt": round(self.belt, 1),
            "wave": [round(x, 1) for x in self.wave],
            "auto_plant": self.auto_plant,
        }


# =============================================================================
# 14. MODERN HTML5 / SVG ETKİLEŞİMLİ WEB ARAYÜZÜ (VS CODE RUN ▶ VARSAYILANI)
# =============================================================================

HTML_UI = r"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Siemens S7-1200 PLC Simülatörü (65 Simülasyon)</title>
<style>
  :root {
    --bg: #f1f5f9;
    --card: #ffffff;
    --border: #e2e8f0;
    --navy: #0b1324;
    --navy2: #162238;
    --text: #0f172a;
    --muted: #64748b;
    --green: #22c55e;
    --green-dark: #16a34a;
    --blue: #3b82f6;
    --red: #ef4444;
    --amber: #f59e0b;
    --pink-bg: #fdf2f8;
    --pink-fg: #be185d;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, sans-serif;
    background: var(--bg); color: var(--text);
    display: flex; height: 100vh; overflow: hidden;
  }
  /* Sol Menü */
  .sidebar {
    width: 310px; min-width: 280px; background: #0f172a; color: #e2e8f0;
    display: flex; flex-direction: column; border-right: 1px solid #1e293b;
  }
  .sb-head { padding: 14px 16px; border-bottom: 1px solid #1e293b; }
  .sb-head h2 { font-size: 15px; font-weight: 700; color: #34d399; letter-spacing: .2px; }
  .sb-head p { font-size: 11px; color: #94a3b8; margin-top: 2px; }
  .sb-search { padding: 10px 12px; border-bottom: 1px solid #1e293b; }
  .sb-search input {
    width: 100%; padding: 7px 10px; border-radius: 8px; border: 1px solid #334155;
    background: #1e293b; color: #f8fafc; font-size: 12px; outline: none;
  }
  .sb-search input:focus { border-color: var(--green); }
  .sb-list { flex: 1; overflow-y: auto; padding: 6px 8px; }
  .sb-ch {
    font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .5px;
    color: #60a5fa; padding: 10px 8px 4px; position: sticky; top: 0; background: #0f172a;
  }
  .sb-item {
    display: flex; align-items: center; gap: 8px; padding: 7px 10px; border-radius: 8px;
    cursor: pointer; font-size: 12.5px; color: #cbd5e1; transition: background .15s;
  }
  .sb-item:hover { background: #1e293b; color: #fff; }
  .sb-item.active { background: #1d4ed8; color: #fff; font-weight: 600; }
  .sb-code {
    font-family: Consolas, monospace; font-size: 11px; padding: 1px 6px; border-radius: 5px;
    background: rgba(255,255,255,.1); color: #93c5fd; flex-shrink: 0;
  }
  .sb-item.active .sb-code { background: rgba(255,255,255,.22); color: #fff; }
  .sb-foot { padding: 10px 12px; border-top: 1px solid #1e293b; }

  /* Sağ Ana İçerik */
  .main { flex: 1; overflow-y: auto; padding: 18px 26px 28px; display: flex; flex-direction: column; gap: 14px; }
  .topbar {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px;
    background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 8px 14px;
    box-shadow: 0 2px 8px rgba(15,23,42,.04);
  }
  .tb-group { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .btn {
    border: 1px solid var(--border); background: #f8fafc; color: var(--text);
    padding: 6px 11px; border-radius: 8px; font-size: 12px; font-weight: 600; cursor: pointer;
    transition: all .15s;
  }
  .btn:hover { background: #e2e8f0; }
  .btn-primary { background: var(--green-dark); border-color: var(--green-dark); color: #fff; }
  .btn-primary:hover { background: #15803d; }
  .btn-primary.running { background: #d97706; border-color: #d97706; }
  .btn-dark { background: #1e293b; border-color: #334155; color: #f8fafc; width: 100%; }
  .btn-dark:hover { background: #334155; }
  select.tb-sel {
    padding: 5px 8px; border-radius: 8px; border: 1px solid var(--border);
    background: #fff; font-size: 12px; font-weight: 600;
  }
  .clock-pill {
    font-family: Consolas, monospace; font-size: 12px; font-weight: 700;
    background: #0f172a; color: #34d399; padding: 5px 10px; border-radius: 8px;
  }

  /* Başlık Bölümü (Görseldeki Gibi Ortalı) */
  .hero { text-align: center; padding: 4px 12px 2px; }
  .hero h1 { font-size: 24px; font-weight: 800; color: #0f172a; letter-spacing: -.3px; }
  .hero-logic {
    margin: 7px auto 6px; display: inline-flex; align-items: center; gap: 6px;
    font-size: 13px; color: var(--muted);
  }
  .hero-logic code {
    font-family: Consolas, monospace; font-size: 12.5px; font-weight: 600;
    background: var(--pink-bg); color: var(--pink-fg); padding: 3px 10px; border-radius: 7px;
    border: 1px solid #fbcfe8;
  }
  .hero-desc { max-width: 780px; margin: 0 auto; font-size: 13.5px; color: var(--muted); line-height: 1.45; }

  /* Koyu Lacivert Canlı Ladder Kartı */
  .ladder-card {
    background: radial-gradient(circle at 50% 0%, #152238 0%, var(--navy) 75%);
    border-radius: 16px; padding: 14px 18px;
    box-shadow: 0 14px 32px rgba(15,23,42,.18);
    border: 1px solid #1e293b;
  }
  .ladder-hint {
    display: flex; justify-content: space-between; align-items: center;
    font-size: 11px; color: #94a3b8; margin-bottom: 6px; padding: 0 4px;
  }
  #ladder-svg { width: 100%; display: block; user-select: none; }
  .clickable-contact { cursor: pointer; }
  .clickable-contact:hover rect { stroke: #38bdf8; stroke-width: 2; }

  /* Alt Beyaz İki Sütunlu Kart */
  .lower-card {
    background: var(--card); border: 1px solid var(--border); border-radius: 16px;
    box-shadow: 0 6px 20px rgba(15,23,42,.06);
    display: grid; grid-template-columns: 1fr 1.05fr; gap: 0; overflow: hidden;
  }
  .panel-left { padding: 20px 24px; border-right: 1px solid var(--border); }
  .panel-right { padding: 20px 24px; display: flex; flex-direction: column; align-items: center; }
  .sec-title {
    font-size: 12px; font-weight: 800; letter-spacing: .7px; text-transform: uppercase;
    color: #475569; margin-bottom: 14px; width: 100%; display: flex; align-items: center; justify-content: space-between;
  }
  .input-row {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    border: 1px solid var(--border); border-radius: 12px; padding: 11px 14px; margin-bottom: 10px;
    background: #fcfdff; transition: border-color .15s, box-shadow .15s;
  }
  .input-row:hover { border-color: #cbd5e1; box-shadow: 0 2px 6px rgba(15,23,42,.04); }
  .in-meta { display: flex; flex-direction: column; gap: 2px; }
  .in-name { font-size: 14px; font-weight: 700; color: #0f172a; }
  .in-addr { font-family: Consolas, monospace; font-size: 11.5px; color: #64748b; }
  .in-ctrl { display: flex; align-items: center; gap: 8px; }

  /* iOS Tarzı Toggle Switch (Görseldeki Gibi) */
  .switch { position: relative; display: inline-block; width: 48px; height: 26px; flex-shrink: 0; }
  .switch input { opacity: 0; width: 0; height: 0; }
  .slider {
    position: absolute; cursor: pointer; inset: 0; background: #cbd5e1;
    border-radius: 26px; transition: .2s;
  }
  .slider:before {
    position: absolute; content: ""; height: 20px; width: 20px; left: 3px; bottom: 3px;
    background: #fff; border-radius: 50%; transition: .2s;
    box-shadow: 0 1px 3px rgba(0,0,0,.25);
  }
  input:checked + .slider { background: #22c55e; }
  input:checked + .slider:before { transform: translateX(22px); }

  .pulse-btn {
    font-size: 11px; font-weight: 700; padding: 4px 8px; border-radius: 6px;
    border: 1px solid #cbd5e1; background: #f8fafc; color: #334155; cursor: pointer;
  }
  .pulse-btn:hover { background: #e2e8f0; }

  .range-wrap { display: flex; align-items: center; gap: 8px; min-width: 190px; }
  .range-wrap input[type=range] { flex: 1; accent-color: #16a34a; cursor: pointer; }
  .num-box {
    width: 72px; padding: 4px 6px; border: 1px solid #cbd5e1; border-radius: 6px;
    font-family: Consolas, monospace; font-size: 12px; text-align: right;
  }

  /* Fiziksel Çıktı Alanı */
  .phys-box {
    width: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center;
    padding: 6px 0;
  }
  #phys-svg { width: 100%; max-width: 390px; height: 215px; display: block; }
  .status-pill {
    margin-top: 10px; padding: 5px 14px; border-radius: 999px; font-size: 12px; font-weight: 800;
    letter-spacing: .3px; background: #e2e8f0; color: #475569; transition: all .2s;
  }
  .status-pill.on { background: #dcfce7; color: #15803d; box-shadow: 0 0 12px rgba(34,197,94,.25); }
  .status-pill.warn { background: #fef3c7; color: #b45309; }
  .status-pill.err { background: #fee2e2; color: #b91c1c; }

  .badges-wrap {
    margin-top: 12px; width: 100%; display: flex; flex-wrap: wrap; gap: 6px; justify-content: center;
  }
  .badge {
    font-family: Consolas, monospace; font-size: 11.5px; padding: 4px 9px; border-radius: 8px;
    border: 1px solid var(--border); background: #f8fafc; color: #334155; display: inline-flex; align-items: center; gap: 5px;
  }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: #94a3b8; display: inline-block; }
  .dot.on-green { background: #22c55e; box-shadow: 0 0 6px #22c55e; }
  .dot.on-red { background: #ef4444; box-shadow: 0 0 6px #ef4444; }
  .dot.on-amber { background: #f59e0b; box-shadow: 0 0 6px #f59e0b; }
  .dot.on-blue { background: #3b82f6; box-shadow: 0 0 6px #3b82f6; }

  .toast {
    position: fixed; right: 20px; bottom: 20px; background: #0f172a; color: #f8fafc;
    padding: 10px 16px; border-radius: 10px; font-size: 12.5px; font-weight: 600;
    box-shadow: 0 10px 25px rgba(0,0,0,.25); opacity: 0; pointer-events: none; transition: opacity .25s;
  }
  .toast.show { opacity: 1; }
  @media (max-width: 980px) {
    .lower-card { grid-template-columns: 1fr; }
    .panel-left { border-right: none; border-bottom: 1px solid var(--border); }
  }
</style>
</head>
<body>

<aside class="sidebar">
  <div class="sb-head">
    <h2>Siemens S7-1200 PLC</h2>
    <p>65 İnteraktif Simülasyon (PDF s. 178–380)</p>
  </div>
  <div class="sb-search">
    <input id="search" type="text" placeholder="Örnek, bölüm veya komut ara..." />
  </div>
  <div class="sb-list" id="sim-list"></div>
  <div class="sb-foot">
    <button class="btn btn-dark" onclick="testAll()">✓ Tüm 65 Simülasyonu Test Et</button>
  </div>
</aside>

<main class="main">
  <div class="topbar">
    <div class="tb-group">
      <button id="btn-run" class="btn btn-primary" onclick="toggleRun()">▶ Otomatik Tarama</button>
      <select id="speed" class="tb-sel">
        <option value="1">1x</option>
        <option value="2">2x</option>
        <option value="5">5x</option>
        <option value="10">10x</option>
      </select>
      <button class="btn" onclick="stepMs(25)">+25ms</button>
      <button class="btn" onclick="stepMs(100)">+100ms</button>
      <button class="btn" onclick="stepMs(500)">+500ms</button>
      <button class="btn" onclick="stepMs(1000)">+1s</button>
      <button class="btn" onclick="stepMs(5000)">+5s</button>
    </div>
    <div class="tb-group">
      <span id="clock" class="clock-pill">t = 0.00 s</span>
      <button class="btn" onclick="resetSim()">↺ Sıfırla</button>
      <button class="btn" onclick="testOne()">✓ Test Et</button>
    </div>
  </div>

  <section class="hero">
    <h1 id="title">Yükleniyor...</h1>
    <div class="hero-logic">Mantık: <code id="logic">...</code></div>
    <p class="hero-desc" id="desc"></p>
  </section>

  <section class="ladder-card">
    <div class="ladder-hint">
      <span>CANLI LADDER DİYAGRAMI (Giriş kontaklarına doğrudan tıklayabilirsiniz)</span>
      <span id="pages-lbl"></span>
    </div>
    <svg id="ladder-svg" viewBox="0 0 920 220"></svg>
  </section>

  <section class="lower-card">
    <div class="panel-left">
      <div class="sec-title">
        <span>KONTROL PANELİ (GİRİŞLER)</span>
      </div>
      <div id="inputs-box"></div>
    </div>
    <div class="panel-right">
      <div class="sec-title">
        <span id="out-sec-title">FİZİKSEL ÇIKTI</span>
        <label id="auto-plant-wrap" style="display:none; align-items:center; gap:6px; font-size:11px; text-transform:none; cursor:pointer;">
          <span>Otomatik Sensör</span>
          <span class="switch" style="width:36px;height:20px;">
            <input id="auto-plant-chk" type="checkbox" checked onchange="setAutoPlant(this.checked)" />
            <span class="slider"></span>
          </span>
        </label>
      </div>
      <div class="phys-box">
        <svg id="phys-svg" viewBox="0 0 360 210"></svg>
        <div id="status-pill" class="status-pill">BEKLEMEDE</div>
        <div id="badges-box" class="badges-wrap"></div>
      </div>
    </div>
  </section>
</main>

<div id="toast" class="toast"></div>

<script>
let catalog = [];
let state = null;
let running = false;
let timerId = null;
let curIndex = 0;

async function api(path, body = null) {
  const opt = body ? { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) } : {};
  const r = await fetch(path, opt);
  return await r.json();
}

function toast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), 2600);
}

async function init() {
  catalog = await api('/api/list');
  renderSidebar();
  // Varsayılan olarak 12.Ö15 veya 6.F1 yerine kullanıcı dostu ilk örneği (0) aç
  await selectSim(0);
}

function renderSidebar() {
  const q = document.getElementById('search').value.trim().toLowerCase();
  const box = document.getElementById('sim-list');
  box.innerHTML = '';
  let lastCh = '';
  catalog.forEach((item, i) => {
    const hay = `${item.code} ${item.title} ${item.chapter} ${item.pages}`.toLowerCase();
    if (q && !hay.includes(q)) return;
    if (item.chapter !== lastCh) {
      lastCh = item.chapter;
      const h = document.createElement('div');
      h.className = 'sb-ch';
      h.textContent = item.chapter;
      box.appendChild(h);
    }
    const row = document.createElement('div');
    row.className = 'sb-item' + (i === curIndex ? ' active' : '');
    row.innerHTML = `<span class="sb-code">${item.code}</span><span>${item.title}</span>`;
    row.onclick = () => selectSim(i);
    box.appendChild(row);
  });
}
document.getElementById('search').addEventListener('input', renderSidebar);

async function selectSim(idx) {
  stopRun();
  curIndex = idx;
  state = await api('/api/select', { index: idx });
  renderSidebar();
  renderAll(true);
}

function toggleRun() {
  if (running) stopRun();
  else startRun();
}
function startRun() {
  running = true;
  const b = document.getElementById('btn-run');
  b.textContent = '⏸ Duraklat';
  b.classList.add('running');
  tick();
}
function stopRun() {
  running = false;
  if (timerId) { clearTimeout(timerId); timerId = null; }
  const b = document.getElementById('btn-run');
  b.textContent = '▶ Otomatik Tarama';
  b.classList.remove('running');
}
async function tick() {
  if (!running) return;
  const mult = parseInt(document.getElementById('speed').value, 10) || 1;
  state = await api('/api/step', { ms: 60 * mult, dt: 30 });
  renderAll(false);
  if (running) timerId = setTimeout(tick, 60);
}

async function stepMs(ms) {
  state = await api('/api/step', { ms, dt: ms <= 100 ? 25 : 50 });
  renderAll(false);
}
async function resetSim() {
  stopRun();
  state = await api('/api/reset', {});
  renderAll(true);
  toast('Simülasyon sıfırlandı.');
}
async function setInput(key, val) {
  state = await api('/api/set', { key, value: val });
  renderAll(false);
}
async function pulseInput(key) {
  state = await api('/api/pulse', { key });
  renderAll(false);
}
async function setAutoPlant(en) {
  state = await api('/api/auto_plant', { enabled: en });
  renderAll(false);
}
async function testOne() {
  stopRun();
  const res = await api('/api/test', {});
  state = res.state;
  renderAll(true);
  toast(res.ok ? `✓ PASS: [${state.code}] doğrulama geçti!` : `✗ FAIL: ${res.error}`);
}
async function testAll() {
  stopRun();
  const res = await api('/api/test_all', {});
  toast(`Toplu Test: ${res.passed}/${res.total} PASS, ${res.failed} FAIL`);
}

function renderAll(rebuildInputs) {
  if (!state) return;
  document.getElementById('title').textContent = `[${state.code}] ${state.title}`;
  document.getElementById('logic').textContent = state.logic;
  document.getElementById('desc').textContent = state.description;
  document.getElementById('pages-lbl').textContent = `PDF ${state.pages}`;
  document.getElementById('clock').textContent = `t = ${(state.time_ms / 1000).toFixed(2)} s`;

  const apWrap = document.getElementById('auto-plant-wrap');
  apWrap.style.display = state.has_auto_plant ? 'inline-flex' : 'none';
  document.getElementById('auto-plant-chk').checked = state.plant.auto_plant;

  if (rebuildInputs) buildInputsUI();
  else syncInputsUI();

  renderLadder(state.ladder);
  renderPhysical(state);
  renderBadges(state);
}

function buildInputsUI() {
  const box = document.getElementById('inputs-box');
  box.innerHTML = '';
  if (!state.inputs.length) {
    box.innerHTML = '<div style="color:#64748b;font-size:13px;padding:12px;">Harici giriş bulunmuyor — Otomatik Tarama veya adım düğmeleriyle izleyin.</div>';
    return;
  }
  state.inputs.forEach(inp => {
    const row = document.createElement('div');
    row.className = 'input-row';
    const nc = inp.is_nc ? ' (NC: 1=Normal, 0=Basılı)' : '';
    let ctrl = '';
    if (inp.kind === 'bool') {
      ctrl = `
        <button class="pulse-btn" onclick="pulseInput('${inp.key}')">Darbe</button>
        <label class="switch">
          <input id="in_${inp.key}" type="checkbox" ${inp.value ? 'checked' : ''} onchange="setInput('${inp.key}', this.checked)" />
          <span class="slider"></span>
        </label>`;
    } else {
      const step = inp.kind === 'int' ? 1 : 0.1;
      ctrl = `
        <div class="range-wrap">
          <input id="rng_${inp.key}" type="range" min="${inp.min_val}" max="${inp.max_val}" step="${step}" value="${inp.value}"
                 oninput="document.getElementById('num_${inp.key}').value=this.value; setInput('${inp.key}', Number(this.value));" />
          <input id="num_${inp.key}" class="num-box" type="number" step="${step}" value="${inp.value}"
                 onchange="document.getElementById('rng_${inp.key}').value=this.value; setInput('${inp.key}', Number(this.value));" />
        </div>`;
    }
    row.innerHTML = `
      <div class="in-meta">
        <span class="in-name">${inp.label}</span>
        <span class="in-addr">${inp.addr}${nc}</span>
      </div>
      <div class="in-ctrl">${ctrl}</div>`;
    box.appendChild(row);
  });
}

function syncInputsUI() {
  state.inputs.forEach(inp => {
    if (inp.kind === 'bool') {
      const el = document.getElementById('in_' + inp.key);
      if (el) el.checked = Boolean(inp.value);
    } else {
      const r = document.getElementById('rng_' + inp.key);
      const n = document.getElementById('num_' + inp.key);
      if (r && document.activeElement !== r) r.value = inp.value;
      if (n && document.activeElement !== n) n.value = inp.value;
    }
  });
}

/* ============================================================================
   CANLI SVG LADDER DİYAGRAMI (Neon +24V Yeşil / 0V Mavi Ray + Enerji Akışı)
   ============================================================================ */
function renderLadder(rungs) {
  const svg = document.getElementById('ladder-svg');
  const W = 920, railL = 56, railR = 864;
  // Her basamağın yüksekliğini dallara göre hesapla
  let yCursor = 46;
  const rungYs = [];
  rungs.forEach(r => {
    let maxBranches = 1;
    r.nodes.forEach(n => { if (n.type === 'parallel') maxBranches = Math.max(maxBranches, n.branches.length); });
    const h = Math.max(106, maxBranches * 66 + 34);
    rungYs.push({ y: yCursor, h, midY: yCursor + h / 2 });
    yCursor += h + 14;
  });
  const totalH = Math.max(210, yCursor + 18);
  svg.setAttribute('viewBox', `0 0 ${W} ${totalH}`);

  let out = `<defs>
    <filter id="glowG" x="-40%" y="-40%" width="180%" height="180%">
      <feGaussianBlur stdDeviation="3.2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
    <filter id="glowB" x="-40%" y="-40%" width="180%" height="180%">
      <feGaussianBlur stdDeviation="3.2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
  </defs>`;

  // +24V Sol Ray (Neon Yeşil) ve 0V Sağ Ray (Neon Mavi)
  out += `<text x="${railL}" y="22" text-anchor="middle" fill="#94a3b8" font-size="12" font-weight="700">+24V</text>`;
  out += `<text x="${railR}" y="22" text-anchor="middle" fill="#94a3b8" font-size="12" font-weight="700">0V</text>`;
  out += `<line x1="${railL}" y1="32" x2="${railL}" y2="${totalH - 18}" stroke="#22c55e" stroke-width="4" stroke-linecap="round" filter="url(#glowG)"/>`;
  out += `<line x1="${railR}" y1="32" x2="${railR}" y2="${totalH - 18}" stroke="#3b82f6" stroke-width="4" stroke-linecap="round" filter="url(#glowB)"/>`;

  const wire = (x1, y1, x2, y2, on, blueEnd = false) => {
    if (blueEnd) return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="#3b82f6" stroke-width="3.2" filter="url(#glowB)"/>`;
    return on
      ? `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="#22c55e" stroke-width="3.4" filter="url(#glowG)"/>`
      : `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="#475569" stroke-width="2.6"/>`;
  };

  function drawNode(node, x1, x2, y, powerIn) {
    const cx = (x1 + x2) / 2;
    if (node.type === 'contact') {
      const pOut = powerIn && node.passing;
      const stroke = pOut ? '#22c55e' : (node.passing ? '#38bdf8' : '#64748b');
      const flt = pOut ? ' filter="url(#glowG)"' : '';
      const clickAttr = node.input_key ? ` class="clickable-contact" onclick="toggleLadderContact('${node.input_key}')"` : '';
      let g = `<g${clickAttr}>`;
      g += wire(x1, y, cx - 14, y, powerIn);
      g += wire(cx + 14, y, x2, y, pOut);
      // Yarı saydam arka kutu (görseldeki gibi)
      g += `<rect x="${cx - 18}" y="${y - 22}" width="36" height="44" rx="4" fill="${pOut ? 'rgba(34,197,94,0.16)' : 'rgba(51,65,85,0.35)'}" stroke="transparent"/>`;
      // Kontak çizgileri | | veya |/|
      g += `<line x1="${cx - 12}" y1="${y - 16}" x2="${cx - 12}" y2="${y + 16}" stroke="${stroke}" stroke-width="3.2" stroke-linecap="round"${flt}/>`;
      g += `<line x1="${cx + 12}" y1="${y - 16}" x2="${cx + 12}" y2="${y + 16}" stroke="${stroke}" stroke-width="3.2" stroke-linecap="round"${flt}/>`;
      if (node.style === 'NC') {
        g += `<line x1="${cx - 9}" y1="${y + 13}" x2="${cx + 9}" y2="${y - 13}" stroke="${stroke}" stroke-width="2.8" stroke-linecap="round"${flt}/>`;
      } else if (node.style === 'P' || node.style === 'N') {
        g += `<text x="${cx}" y="${y + 5}" text-anchor="middle" fill="${stroke}" font-size="14" font-weight="800">${node.style}</text>`;
      }
      g += `<text x="${cx}" y="${y - 28}" text-anchor="middle" fill="#e2e8f0" font-size="11.5" font-weight="600">${node.label}</text>`;
      g += `<text x="${cx}" y="${y + 34}" text-anchor="middle" fill="#94a3b8" font-size="10.5" font-family="Consolas,monospace">(${node.addr})</text>`;
      g += `</g>`;
      return { svg: g, pOut };
    }
    if (node.type === 'block') {
      const pOut = Boolean(node.q);
      const bw = Math.min(132, Math.max(92, (x2 - x1) - 24));
      const bx = cx - bw / 2, by = y - 26, bh = 52;
      const border = pOut ? '#22c55e' : (powerIn && node.active ? '#38bdf8' : '#475569');
      const bg = pOut ? 'rgba(34,197,94,0.16)' : '#162238';
      let g = wire(x1, y, bx, y, powerIn);
      g += wire(bx + bw, y, x2, y, pOut);
      g += `<rect x="${bx}" y="${by}" width="${bw}" height="${bh}" rx="8" fill="${bg}" stroke="${border}" stroke-width="2.2"${pOut ? ' filter="url(#glowG)"' : ''}/>`;
      g += `<text x="${cx}" y="${by + 16}" text-anchor="middle" fill="#f8fafc" font-size="11.5" font-weight="800">${node.name}</text>`;
      g += `<text x="${cx}" y="${by + 31}" text-anchor="middle" fill="#93c5fd" font-size="10" font-family="Consolas,monospace">${node.sub}</text>`;
      g += `<text x="${cx}" y="${by + 45}" text-anchor="middle" fill="${pOut ? '#4ade80' : '#cbd5e1'}" font-size="10" font-family="Consolas,monospace">${node.info}</text>`;
      return { svg: g, pOut };
    }
    if (node.type === 'coil') {
      const on = Boolean(node.active);
      const stroke = on ? '#22c55e' : '#64748b';
      const flt = on ? ' filter="url(#glowG)"' : '';
      let g = wire(x1, y, cx - 22, y, powerIn || on);
      g += wire(cx + 22, y, x2, y, false, true);
      g += `<rect x="${cx - 24}" y="${y - 22}" width="48" height="44" rx="10" fill="${on ? 'rgba(34,197,94,0.2)' : 'rgba(51,65,85,0.35)'}"/>`;
      g += `<path d="M ${cx - 14} ${y - 14} A 17 17 0 0 0 ${cx - 14} ${y + 14}" fill="none" stroke="${stroke}" stroke-width="3.2" stroke-linecap="round"${flt}/>`;
      g += `<path d="M ${cx + 14} ${y - 14} A 17 17 0 0 1 ${cx + 14} ${y + 14}" fill="none" stroke="${stroke}" stroke-width="3.2" stroke-linecap="round"${flt}/>`;
      const txt = node.style === '(S)' ? 'S' : (node.style === '(R)' ? 'R' : (on ? 'ON' : 'OFF'));
      g += `<text x="${cx}" y="${y + 4}" text-anchor="middle" fill="${on ? '#4ade80' : '#94a3b8'}" font-size="11" font-weight="800">${txt}</text>`;
      g += `<text x="${cx}" y="${y - 28}" text-anchor="middle" fill="#f8fafc" font-size="11.5" font-weight="700">${node.label}</text>`;
      g += `<text x="${cx}" y="${y + 34}" text-anchor="middle" fill="#94a3b8" font-size="10.5" font-family="Consolas,monospace">(${node.addr})</text>`;
      return { svg: g, pOut: on };
    }
    if (node.type === 'parallel') {
      const nB = node.branches.length;
      const gap = 64;
      const topY = y - ((nB - 1) * gap) / 2;
      const botY = topY + (nB - 1) * gap;
      const lx = x1 + 14, rx = x2 - 14;
      let g = wire(x1, y, lx, y, powerIn);
      let anyOut = false;
      const branchOuts = [];
      node.branches.forEach((br, bi) => {
        const by = topY + bi * gap;
        const segW = (rx - lx) / Math.max(1, br.length);
        let bp = powerIn;
        br.forEach((bn, ni) => {
          const r = drawNode(bn, lx + ni * segW, lx + (ni + 1) * segW, by, bp);
          g += r.svg;
          bp = r.pOut;
        });
        branchOuts.push({ by, bp });
        if (bp) anyOut = true;
      });
      // Sol dikey birleştirici ve düğüm noktaları
      g += wire(lx, topY, lx, botY, powerIn);
      g += wire(rx, topY, rx, botY, anyOut);
      g += wire(rx, y, x2, y, anyOut);
      [topY, botY, y].forEach(py => {
        g += `<circle cx="${lx}" cy="${py}" r="4.5" fill="${powerIn ? '#22c55e' : '#64748b'}"${powerIn ? ' filter="url(#glowG)"' : ''}/>`;
        g += `<circle cx="${rx}" cy="${py}" r="4.5" fill="${anyOut ? '#22c55e' : '#64748b'}"${anyOut ? ' filter="url(#glowG)"' : ''}/>`;
      });
      return { svg: g, pOut: anyOut };
    }
    return { svg: '', pOut: powerIn };
  }

  rungs.forEach((r, ri) => {
    const { y, midY } = rungYs[ri];
    out += `<text x="${railL + 14}" y="${y + 8}" fill="#64748b" font-size="10.5" font-weight="700">${r.title}</text>`;
    const nodes = r.nodes;
    const weights = nodes.map(n => n.type === 'parallel' ? Math.max(1.8, Math.max(...n.branches.map(b => b.length)) * 0.9) : (n.type === 'block' ? 1.25 : 1.0));
    const sumW = weights.reduce((a, b) => a + b, 0);
    const span = railR - railL;
    let x = railL;
    let p = true;
    nodes.forEach((n, ni) => {
      const w = (weights[ni] / sumW) * span;
      const res = drawNode(n, x, x + w, midY, p);
      out += res.svg;
      p = res.pOut;
      x += w;
    });
    if (nodes.length && nodes[nodes.length - 1].type !== 'coil') {
      out += wire(x, midY, railR, midY, false, true);
    }
  });
  svg.innerHTML = out;
}

function toggleLadderContact(key) {
  const inp = state.inputs.find(i => i.key === key);
  if (!inp || inp.kind !== 'bool') return;
  setInput(key, !inp.value);
}

/* ============================================================================
   FİZİKSEL ÇIKTI ANİMASYONLARI (16 ÖZEL SVG SAHNESİ)
   ============================================================================ */
function renderPhysical(st) {
  const svg = document.getElementById('phys-svg');
  const pill = document.getElementById('status-pill');
  const v = st.visual;
  const o = {}; st.outputs.forEach(x => o[x.key] = x.value);
  const inp = {}; st.inputs.forEach(x => inp[x.key] = x.value);
  const intr = {}; st.internals.forEach(x => intr[x.key] = x.value);
  const pl = st.plant;

  let s = '';
  let statusTxt = 'BEKLEMEDE', pillCls = '';

  if (v === 'door') {
    const openPx = (pl.pos / 100) * 68;
    const moving = o.kapi_ac || o.kapi_kapa;
    s = `
      <rect x="65" y="15" width="230" height="175" rx="8" fill="#e2e8f0" stroke="#94a3b8" stroke-width="2"/>
      <rect x="115" y="25" width="130" height="155" fill="#1e293b"/>
      <rect x="${115 - openPx}" y="25" width="65" height="155" fill="#cbd5e1" stroke="#64748b" stroke-width="2"/>
      <rect x="${123 - openPx}" y="48" width="48" height="72" rx="4" fill="#bae6fd" stroke="#7dd3fc"/>
      <rect x="${180 + openPx}" y="25" width="65" height="155" fill="#cbd5e1" stroke="#64748b" stroke-width="2"/>
      <rect x="${189 + openPx}" y="48" width="48" height="72" rx="4" fill="#bae6fd" stroke="#7dd3fc"/>
      ${inp.optik ? `<line x1="115" y1="150" x2="245" y2="150" stroke="#ef4444" stroke-width="3" stroke-dasharray="6,4"/><circle cx="180" cy="150" r="14" fill="#ef4444"/><text x="180" y="154" text-anchor="middle" fill="#fff" font-size="10" font-weight="800">ENGEL</text>` : `<line x1="115" y1="150" x2="245" y2="150" stroke="#22c55e" stroke-width="1.5" stroke-dasharray="4,4"/>`}
      <text x="180" y="203" text-anchor="middle" fill="#475569" font-size="11" font-weight="700">Açıklık: %${Math.round(pl.pos)}</text>`;
    if (inp.optik && intr.kapama_hafiza) { statusTxt = 'OPTİK ENGEL — KAPAMA DURAKLATILDI'; pillCls = 'err'; }
    else if (o.kapi_ac) { statusTxt = 'KAPI AÇILIYOR (Q0.0)'; pillCls = 'on'; }
    else if (o.kapi_kapa) { statusTxt = 'KAPI KAPANIYOR (Q0.1)'; pillCls = 'warn'; }
    else if (pl.pos >= 95) { statusTxt = 'KAPI TAM AÇIK'; pillCls = 'on'; }
    else { statusTxt = 'KAPI KAPALI'; }
  }
  else if (v === 'press') {
    const drop = st.code === '12.Ö2' ? (o.p ? 62 : 0) : (pl.pos / 100) * 62;
    const act = o.pres_asagi || o.asagiya || o.p;
    const up = o.pres_yukari || o.yukariya;
    s = `
      <rect x="85" y="165" width="190" height="22" rx="4" fill="#334155"/>
      <rect x="145" y="135" width="70" height="30" rx="4" fill="#f59e0b" stroke="#b45309" stroke-width="2"/>
      <rect x="152" y="12" width="56" height="58" rx="4" fill="#64748b" stroke="#334155" stroke-width="2"/>
      <rect x="172" y="${40 + drop}" width="16" height="45" fill="#94a3b8"/>
      <rect x="125" y="${80 + drop}" width="110" height="16" rx="3" fill="${act ? '#ef4444' : (up ? '#3b82f6' : '#475569')}"/>
      <text x="180" y="154" text-anchor="middle" fill="#fff" font-size="10" font-weight="700">PARÇA</text>`;
    if (act) { statusTxt = 'PRES AŞAĞI / PRESLEME AKTİF'; pillCls = 'on'; }
    else if (up) { statusTxt = 'PRES YUKARI ÇIKIYOR'; pillCls = 'warn'; }
    else { statusTxt = 'PRES BEKLEMEDE'; }
  }
  else if (v === 'fan') {
    const on = o.havalandirma || o.yesil || o.sari;
    const col = o.yesil || o.havalandirma ? '#22c55e' : (o.sari ? '#f59e0b' : '#94a3b8');
    s = `
      <circle cx="180" cy="105" r="72" fill="#f1f5f9" stroke="${col}" stroke-width="5"/>
      <g transform="translate(180,105) rotate(${pl.rotor})">
        <ellipse cx="0" cy="-34" rx="14" ry="30" fill="${col}"/>
        <ellipse cx="0" cy="34" rx="14" ry="30" fill="${col}"/>
        <ellipse cx="-34" cy="0" rx="30" ry="14" fill="${col}"/>
        <ellipse cx="34" cy="0" rx="30" ry="14" fill="${col}"/>
        <circle cx="0" cy="0" r="14" fill="#1e293b"/>
      </g>`;
    if (st.code === '12.Ö6') {
      statusTxt = o.yesil ? 'HAVALANDIRMA YETERLİ (YEŞİL)' : (o.sari ? 'ORTA HAVALANDIRMA (SARI)' : 'YETERSİZ HAVALANDIRMA (KIRMIZI)');
      pillCls = o.yesil ? 'on' : (o.sari ? 'warn' : 'err');
    } else {
      statusTxt = on ? 'HAVALANDIRMA ÇALIŞIYOR' : 'HAVALANDIRMA DURDU';
      pillCls = on ? 'on' : '';
    }
  }
  else if (v === 'scope') {
    const pts = pl.wave.length ? pl.wave.map((val, i) => `${35 + (i / 89) * 295},${175 - (val / 100) * 140}`).join(' ') : '35,175 330,175';
    s = `
      <rect x="20" y="18" width="320" height="172" rx="10" fill="#0b1324" stroke="#334155" stroke-width="2"/>
      <line x1="35" y1="35" x2="330" y2="35" stroke="#1e293b" stroke-dasharray="4,4"/>
      <line x1="35" y1="105" x2="330" y2="105" stroke="#1e293b" stroke-dasharray="4,4"/>
      <line x1="35" y1="175" x2="330" y2="175" stroke="#334155"/>
      <polyline points="${pts}" fill="none" stroke="#22c55e" stroke-width="3"/>
      <text x="30" y="30" fill="#64748b" font-size="9">MAX</text>
      <text x="30" y="184" fill="#64748b" font-size="9">0</text>`;
    const vOut = o.volt !== undefined ? `${o.volt} V (QW80=${o.analog_cikis})` : (o.a ? 'DARBE = 1 (ON)' : 'DARBE = 0 (OFF)');
    statusTxt = `DALGA ÇIKIŞI: ${vOut}`;
    pillCls = (o.a || o.analog_cikis > 0) ? 'on' : '';
  }
  else if (v === 'motor') {
    const on = st.outputs.some(x => x.kind === 'bool' && x.value);
    const col = on ? '#22c55e' : '#94a3b8';
    s = `
      <rect x="95" y="45" width="170" height="115" rx="16" fill="#1e293b" stroke="${col}" stroke-width="4"/>
      <g transform="translate(180,102) rotate(${pl.rotor})">
        <circle cx="0" cy="0" r="38" fill="none" stroke="${col}" stroke-width="5" stroke-dasharray="14,8"/>
        <line x1="-26" y1="0" x2="26" y2="0" stroke="#f8fafc" stroke-width="4"/>
        <line x1="0" y1="-26" x2="0" y2="26" stroke="#f8fafc" stroke-width="4"/>
      </g>
      <text x="180" y="184" text-anchor="middle" fill="#475569" font-size="11.5" font-weight="700">3~ ASENKRON MOTOR</text>`;
    if (st.code === '6.Ö4') statusTxt = o.k3 ? 'ÜÇGEN (Δ) ÇALIŞMA' : (o.k2 ? 'YILDIZ (Y) YOL VERME' : 'MOTOR DURDU');
    else if (st.code === '9.Ö6') { statusTxt = `P=${o.aktif_guc.toFixed(0)}W | Q=${o.reaktif_guc.toFixed(0)}VAr | S=${o.gorunur_guc.toFixed(0)}VA`; pillCls = 'on'; }
    else statusTxt = on ? 'MOTOR ÇALIŞIYOR' : 'MOTOR DURDU';
    if (on) pillCls = 'on';
  }
  else if (v === 'traffic') {
    const led = (x, y, on, c) => `<circle cx="${x}" cy="${y}" r="14" fill="${on ? c : '#334155'}" stroke="#0f172a" stroke-width="2"/>`;
    s = `
      <rect x="75" y="20" width="68" height="150" rx="12" fill="#0f172a"/>
      ${led(109, 50, o.kirmizi1, '#ef4444')}${led(109, 95, o.sari1, '#f59e0b')}${led(109, 140, o.yesil1, '#22c55e')}
      <text x="109" y="190" text-anchor="middle" fill="#0f172a" font-size="12" font-weight="800">YOL 1</text>
      <rect x="217" y="20" width="68" height="150" rx="12" fill="#0f172a"/>
      ${led(251, 50, o.kirmizi2, '#ef4444')}${led(251, 95, o.sari2, '#f59e0b')}${led(251, 140, o.yesil2, '#22c55e')}
      <text x="251" y="190" text-anchor="middle" fill="#0f172a" font-size="12" font-weight="800">YOL 2</text>`;
    statusTxt = `Döngü: ${(intr.sure / 1000).toFixed(1)}s / 64.0s`;
    pillCls = 'on';
  }
  else if (v === 'tank') {
    if (st.code === '12.Ö10') {
      const pumps = [o.p1, o.p2, o.p3, o.p4];
      const kws = ['3kW','2kW','7kW','5kW'];
      s = pumps.map((on, i) => {
        const x = 28 + i * 82, h = (pl.levels[i] / 100) * 110;
        return `<rect x="${x}" y="35" width="58" height="115" rx="6" fill="#e2e8f0" stroke="${on ? '#22c55e' : '#64748b'}" stroke-width="2.5"/>
          <rect x="${x+2}" y="${148 - h}" width="54" height="${h}" rx="4" fill="#38bdf8"/>
          <text x="${x+29}" y="25" text-anchor="middle" fill="#0f172a" font-size="11" font-weight="700">T${i+1} (${kws[i]})</text>
          <text x="${x+29}" y="170" text-anchor="middle" fill="${on ? '#16a34a' : '#64748b'}" font-size="11" font-weight="800">${on ? 'POMPA ON' : 'DURDU'}</text>`;
      }).join('');
      statusTxt = `TOPLAM GÜÇ: ${o.toplam_kw} kW / 10 kW`;
      pillCls = o.toplam_kw > 0 ? 'on' : '';
    } else {
      let pct = 50;
      if (st.code === '12.Ö20') pct = pl.level;
      else if (st.code === '11.Ö3') pct = (inp.seviye / 27648) * 100;
      else if (st.code === '10.Ö1') pct = (inp.sensor / 27648) * 100;
      else if (st.code === '11.Ö4') pct = (inp.sensor / 27648) * 100;
      else if (st.code === '11.Ö1') pct = (inp.analog_giris / 27648) * 100;
      const fillH = Math.max(0, Math.min(100, pct)) * 1.25;
      const heat = o.isitici;
      const mix = o.karistirici > 0 || o.karistirici === true;
      s = `
        <rect x="115" y="30" width="130" height="135" rx="12" fill="#f1f5f9" stroke="#475569" stroke-width="3"/>
        <rect x="118" y="${162 - fillH}" width="124" height="${fillH}" rx="8" fill="${heat ? '#fb923c' : '#38bdf8'}"/>
        ${heat ? `<text x="180" y="150" text-anchor="middle" fill="#fff" font-size="11" font-weight="800">ISITICI AKTİF</text>` : ''}
        ${mix ? `<line x1="180" y1="22" x2="180" y2="125" stroke="#0f172a" stroke-width="4"/><ellipse cx="180" cy="125" rx="28" ry="6" fill="#0f172a" transform="rotate(${pl.rotor % 180},180,125)"/>` : ''}
        <text x="180" y="190" text-anchor="middle" fill="#0f172a" font-size="12" font-weight="700">Seviye / Değer: %${Math.round(pct)}</text>`;
      if (st.code === '12.Ö20') {
        statusTxt = o.y1 ? 'Y1 DOLDURUYOR (%50)' : (o.isitici ? 'ISITICI AKTİF (5s)' : (o.y2 ? 'Y2 DOLDURUYOR (%100)' : (o.karistirici > 0 ? `KARIŞTIRICI: ${o.karistirici}` : (o.y3 ? 'Y3 BOŞALTIYOR' : 'HAZIR'))));
        pillCls = (o.y1 || o.y2 || o.isitici || o.karistirici > 0) ? 'on' : (o.y3 ? 'warn' : '');
      } else if (st.code === '10.Ö1') { statusTxt = `SICAKLIK: ${o.sicaklik.toFixed(1)} °C`; pillCls = 'on'; }
      else if (st.code === '11.Ö4') { statusTxt = `SU SICAKLIĞI: ${o.m3} °C`; pillCls = 'on'; }
      else if (st.code === '11.Ö3') { statusTxt = o.yuksek ? 'SEVİYE YÜKSEK (>=%80)' : (o.dusuk ? 'SEVİYE DÜŞÜK (<=%20)' : 'SEVİYE NORMAL'); pillCls = o.yuksek ? 'err' : (o.dusuk ? 'warn' : 'on'); }
      else if (st.code === '9.Ö7') { statusTxt = `KAZAN HACMİ: ${o.hacim.toFixed(2)} m³`; pillCls = 'on'; }
      else if (st.code === '12.Ö7') { statusTxt = o.alarm ? 'BASINÇ ALARMI!' : (o.baslangic ? 'BAŞLANGIÇ (DÜŞÜK BASINÇ)' : 'NORMAL İŞLETİM'); pillCls = o.alarm ? 'err' : (o.normal ? 'on' : 'warn'); }
      else { statusTxt = `ÇIKIŞ: ${o.cikis_volt} V`; pillCls = 'on'; }
    }
  }
  else if (v === 'conveyor') {
    const runningBelt = o.bant_motoru || o.motor || o.b1_m || o.b2_m || o.b3_m || o.m1 || o.m2 || o.m3 || st.code === '7.Ö4';
    const px = 45 + (pl.belt / 100) * 230;
    s = `
      <rect x="35" y="105" width="290" height="34" rx="17" fill="#334155" stroke="#0f172a" stroke-width="3"/>
      <circle cx="52" cy="122" r="10" fill="#94a3b8"/><circle cx="308" cy="122" r="10" fill="#94a3b8"/>
      <rect x="${px}" y="73" width="32" height="30" rx="4" fill="#f59e0b" stroke="#b45309" stroke-width="2"/>
      ${st.code === '7.Ö4' ? `<rect x="160" y="${15 + (pl.pos/100)*45}" width="18" height="35" fill="${o.itme_sil ? '#22c55e' : '#64748b'}"/>` : ''}
      ${(o.ariza_uyari || o.ariza_lambasi) ? `<circle cx="310" cy="40" r="16" fill="#ef4444"/><text x="310" y="44" text-anchor="middle" fill="#fff" font-size="9" font-weight="800">UYARI</text>` : ''}`;
    statusTxt = (o.ariza_uyari || o.ariza_lambasi) ? 'PAKET DEĞİŞTİRME UYARISI!' : (runningBelt ? 'KONVEYÖR ÇALIŞIYOR' : 'KONVEYÖR DURDU');
    pillCls = (o.ariza_uyari || o.ariza_lambasi) ? 'err' : (runningBelt ? 'on' : '');
  }
  else if (v === 'wash') {
    const cy = 22 + (pl.pos / 100) * 88;
    s = `
      <rect x="95" y="105" width="170" height="82" rx="6" fill="#bae6fd" stroke="#0284c7" stroke-width="3"/>
      <line x1="180" y1="8" x2="180" y2="${cy}" stroke="#475569" stroke-width="5"/>
      <rect x="140" y="${cy}" width="80" height="44" rx="6" fill="#f59e0b" stroke="#b45309" stroke-width="2"/>
      <text x="180" y="${cy + 26}" text-anchor="middle" fill="#fff" font-size="11" font-weight="800">SANDIK</text>`;
    statusTxt = o.lamba ? `YIKAMA AKTİF (${intr.yikama_cv}/3)` : 'YIKAMA TAMAMLANDI / HAZIR';
    pillCls = o.lamba ? 'on' : '';
  }
  else if (v === 'elevator') {
    const cy = st.code === '12.Ö18' ? 128 - (pl.pos / 100) * 100 : (o.motor ? 40 : 120);
    s = `
      <rect x="110" y="15" width="140" height="175" rx="8" fill="#e2e8f0" stroke="#64748b" stroke-width="3"/>
      <line x1="180" y1="15" x2="180" y2="${cy}" stroke="#334155" stroke-width="3"/>
      <rect x="132" y="${cy}" width="96" height="54" rx="6" fill="${o.kilit ? '#ef4444' : (o.yukari || o.asagi || o.motor ? '#22c55e' : '#3b82f6')}"/>
      <text x="180" y="${cy + 31}" text-anchor="middle" fill="#fff" font-size="12" font-weight="800">KABİN</text>`;
    if (st.code === '12.Ö18') {
      statusTxt = o.kilit ? 'FREN / KİLİTLEME AKTİF' : (o.yukari ? 'YUKARI ÇIKIYOR' : (o.asagi ? 'AŞAĞI İNİYOR' : (o.bant ? `YÜKLENİYOR (${intr.paket_cv}/5)` : 'BAŞLANGIÇTA HAZIR')));
      pillCls = o.kilit ? 'err' : ((o.yukari || o.asagi || o.bant) ? 'on' : '');
    } else {
      statusTxt = o.motor ? `ASANSÖR ÇALIŞIYOR (${intr.cv} Kişi)` : `HAREKET ENGELİ (${intr.cv} Kişi)`;
      pillCls = o.motor ? 'on' : 'warn';
    }
  }
  else if (v === 'warehouse') {
    const rem = intr.kalan || 0;
    let boxes = '';
    for (let i = 0; i < Math.min(20, Math.max(0, rem)); i++) {
      const bx = 42 + (i % 5) * 28, by = 148 - Math.floor(i / 5) * 28;
      boxes += `<rect x="${bx}" y="${by}" width="22" height="22" rx="3" fill="#f59e0b" stroke="#b45309"/>`;
    }
    s = `
      <rect x="30" y="30" width="160" height="150" rx="8" fill="#f1f5f9" stroke="#64748b" stroke-width="2"/>
      ${boxes}
      <rect x="${205 + (pl.pos/100)*85}" y="130" width="46" height="32" rx="5" fill="${o.tasima_sistemi ? '#22c55e' : '#94a3b8'}"/>
      <text x="110" y="200" text-anchor="middle" fill="#0f172a" font-size="11" font-weight="700">Kalan Paket: ${rem}/20</text>`;
    statusTxt = o.lamba ? 'DEPO BOŞ — UYARI LAMBASI!' : (o.tasima_sistemi ? 'PAKET TAŞINIYOR' : `HAZIR (${rem} Paket)`);
    pillCls = o.lamba ? 'err' : (o.tasima_sistemi ? 'on' : '');
  }
  else if (v === 'parking') {
    const cv = Math.max(0, Math.min(100, intr.arac_sayisi || 0));
    const barW = (cv / 100) * 280;
    const col = o.tam_dolu ? '#ef4444' : (o.yuzde90 || o.yari_dolu ? '#f59e0b' : '#22c55e');
    s = `
      <rect x="40" y="65" width="280" height="44" rx="10" fill="#e2e8f0" stroke="#94a3b8" stroke-width="2"/>
      <rect x="40" y="65" width="${barW}" height="44" rx="10" fill="${col}"/>
      <text x="180" y="93" text-anchor="middle" fill="#0f172a" font-size="16" font-weight="800">${cv} / 100 ARAÇ</text>`;
    statusTxt = o.tam_dolu ? 'TAM DOLU' : (o.yuzde90 ? '%90 DOLU' : (o.yari_dolu ? 'YARI DOLU' : (o.bos_degil ? 'BOŞ DEĞİL' : 'OTOPARK BOŞ')));
    pillCls = o.tam_dolu ? 'err' : ((o.yuzde90 || o.yari_dolu) ? 'warn' : 'on');
  }
  else if (v === 'piston') {
    const ext = (pl.pos / 100) * 140;
    s = `
      <rect x="40" y="70" width="110" height="58" rx="6" fill="#64748b" stroke="#334155" stroke-width="3"/>
      <rect x="${120 + ext}" y="89" width="75" height="20" fill="#94a3b8" stroke="#334155"/>
      <rect x="${192 + ext}" y="78" width="14" height="42" rx="3" fill="${o.disari_role ? '#22c55e' : '#3b82f6'}"/>
      <text x="180" y="165" text-anchor="middle" fill="#0f172a" font-size="14" font-weight="800">Hız: ${o.hiz} mm/s</text>`;
    statusTxt = o.disari_role ? 'PİSTON DIŞARI ÇIKIYOR' : (o.iceri_role ? 'PİSTON GERİ DÖNÜYOR' : `SON HIZ: ${o.hiz} mm/s`);
    pillCls = (o.disari_role || o.iceri_role) ? 'on' : '';
  }
  else if (v === 'building') {
    let floors = '';
    for (let f = 0; f < 5; f++) {
      const on = o[`l${5 - f}`];
      floors += `<rect x="115" y="${20 + f * 34}" width="130" height="28" rx="4" fill="${on ? '#fde047' : '#334155'}" stroke="#0f172a"/>
        <text x="180" y="${38 + f * 34}" text-anchor="middle" fill="${on ? '#0f172a' : '#94a3b8'}" font-size="11" font-weight="800">KAT ${5 - f} ${on ? '☀' : ''}</text>`;
    }
    s = `<rect x="102" y="12" width="156" height="184" rx="8" fill="#1e293b"/>${floors}`;
    statusTxt = intr.uzun_yanma ? 'SÜREKLİ AYDINLATMA MODU' : (o.l1 ? 'NORMAL AYDINLATMA (10s)' : 'LAMBALAR KAPALI');
    pillCls = intr.uzun_yanma ? 'warn' : (o.l1 ? 'on' : '');
  }
  else if (v === 'math') {
    const rows = st.outputs.slice(0, 6).map((x, i) =>
      `<text x="36" y="${46 + i * 26}" fill="#94a3b8" font-size="12" font-weight="700">${x.label}:</text>
       <text x="324" y="${46 + i * 26}" text-anchor="end" fill="#4ade80" font-size="13" font-family="Consolas,monospace" font-weight="800">${typeof x.value === 'number' && !Number.isInteger(x.value) ? x.value.toFixed(4) : x.value}</text>`
    ).join('');
    s = `<rect x="20" y="16" width="320" height="178" rx="12" fill="#0b1324" stroke="#334155" stroke-width="2"/>${rows}`;
    statusTxt = 'HESAP SONUÇLARI GÜNCEL';
    pillCls = 'on';
  }
  else {
    // Varsayılan: Endüstriyel Pilot Lamba / Gösterge Bankası
    const lamps = st.outputs.filter(x => x.kind === 'bool');
    const n = Math.max(1, lamps.length);
    const cols = { green:'#22c55e', red:'#ef4444', amber:'#f59e0b', blue:'#3b82f6' };
    s = lamps.map((lp, i) => {
      const cx = (360 / (n + 1)) * (i + 1);
      const col = lp.value ? (cols[lp.color] || '#22c55e') : '#cbd5e1';
      return `<circle cx="${cx}" cy="95" r="${n > 4 ? 22 : 34}" fill="${col}" stroke="#475569" stroke-width="3"/>
        <text x="${cx}" y="${n > 4 ? 136 : 148}" text-anchor="middle" fill="#0f172a" font-size="11" font-weight="700">${lp.label.slice(0,14)}</text>
        <text x="${cx}" y="${n > 4 ? 150 : 163}" text-anchor="middle" fill="#64748b" font-size="10" font-family="Consolas,monospace">${lp.addr}</text>`;
    }).join('');
    const anyOn = lamps.some(l => l.value);
    statusTxt = anyOn ? 'ÇIKIŞ AKTİF (ON)' : 'TÜM ÇIKIŞLAR PASİF (OFF)';
    pillCls = anyOn ? 'on' : '';
  }

  svg.innerHTML = s;
  pill.textContent = statusTxt;
  pill.className = 'status-pill ' + pillCls;
}

function renderBadges(st) {
  const box = document.getElementById('badges-box');
  let html = '';
  st.outputs.forEach(x => {
    const val = typeof x.value === 'boolean' ? (x.value ? 'ON' : 'OFF') : (typeof x.value === 'number' && !Number.isInteger(x.value) ? x.value.toFixed(3) : x.value);
    const dot = typeof x.value === 'boolean' ? `<span class="dot ${x.value ? 'on-' + x.color : ''}"></span>` : '';
    html += `<span class="badge">${dot}${x.addr}: ${val}</span>`;
  });
  st.internals.forEach(x => {
    const val = typeof x.value === 'boolean' ? (x.value ? '1' : '0') : (typeof x.value === 'number' && !Number.isInteger(x.value) ? x.value.toFixed(3) : x.value);
    html += `<span class="badge" style="background:#eff6ff;border-color:#bfdbfe;color:#1e40af;">${x.label}: ${val}</span>`;
  });
  box.innerHTML = html;
}

init();
</script>
</body>
</html>
"""


# =============================================================================
# 15. YEREL HTTP SUNUCUSU VE ANA GİRİŞ NOKTASI
# =============================================================================

def _serialize_state(sim: SimBase, plant: PlantEngine) -> dict:
    logic, visual, has_auto = SIM_META.get(sim.code, (sim.title, "lamp", False))
    return {
        "code": sim.code,
        "chapter": sim.chapter,
        "title": sim.title,
        "pages": sim.pages,
        "description": sim.description,
        "logic": logic,
        "visual": visual,
        "has_auto_plant": has_auto,
        "time_ms": sim.time_ms,
        "inputs": [
            {
                "key": t.key, "label": t.label, "addr": t.addr, "kind": t.kind,
                "value": getattr(sim, t.key), "min_val": t.min_val, "max_val": t.max_val,
                "is_nc": t.is_nc,
            }
            for t in sim.inputs
        ],
        "outputs": [
            {"key": t.key, "label": t.label, "addr": t.addr, "kind": t.kind, "value": getattr(sim, t.key), "color": t.color}
            for t in sim.outputs
        ],
        "internals": [
            {"key": t.key, "label": t.label, "addr": t.addr, "kind": t.kind, "value": getattr(sim, t.key)}
            for t in sim.internals
        ],
        "ladder": build_ladder(sim),
        "plant": plant.to_dict(),
    }


def run_web(port: int = 8765, open_browser: bool = True) -> None:
    import json
    import socket
    import threading
    import webbrowser
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    lock = threading.Lock()
    ctx = {"sim": SIMULATIONS[0](), "plant": PlantEngine()}
    ctx["sim"].scan(0)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _send_json(self, obj: Any, status: int = 200) -> None:
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _read_json(self) -> dict:
            ln = int(self.headers.get("Content-Length", "0"))
            return json.loads(self.rfile.read(ln).decode("utf-8")) if ln > 0 else {}

        def do_GET(self) -> None:
            if self.path in ("/", "/index.html"):
                body = HTML_UI.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/list":
                items = [
                    {"code": c.code, "chapter": c.chapter, "title": c.title, "pages": c.pages}
                    for c in SIMULATIONS
                ]
                self._send_json(items)
            elif self.path == "/api/state":
                with lock:
                    self._send_json(_serialize_state(ctx["sim"], ctx["plant"]))
            else:
                self.send_error(404)

        def do_POST(self) -> None:
            body = self._read_json()
            with lock:
                sim: SimBase = ctx["sim"]
                plant: PlantEngine = ctx["plant"]

                if self.path == "/api/select":
                    idx = max(0, min(len(SIMULATIONS) - 1, int(body.get("index", 0))))
                    sim = SIMULATIONS[idx]()
                    plant.reset()
                    sim.scan(0)
                    ctx["sim"] = sim
                    self._send_json(_serialize_state(sim, plant))
                elif self.path == "/api/set":
                    key = body.get("key", "")
                    val = body.get("value")
                    for t in sim.inputs:
                        if t.key == key:
                            if t.kind == "bool":
                                setattr(sim, key, bool(val))
                            elif t.kind == "int":
                                setattr(sim, key, int(float(val)))
                            elif t.kind == "float":
                                setattr(sim, key, float(val))
                            break
                    sim.scan(0)
                    plant.update(sim, 0)
                    self._send_json(_serialize_state(sim, plant))
                elif self.path == "/api/pulse":
                    key = body.get("key", "")
                    for t in sim.inputs:
                        if t.key == key and t.kind == "bool":
                            setattr(sim, key, not t.is_nc)
                            sim.scan(100)
                            plant.update(sim, 100)
                            setattr(sim, key, t.is_nc)
                            sim.scan(100)
                            plant.update(sim, 100)
                            break
                    self._send_json(_serialize_state(sim, plant))
                elif self.path == "/api/step":
                    total_ms = max(0, min(60000, int(body.get("ms", 100))))
                    dt = max(10, min(100, int(body.get("dt", 50))))
                    rem = total_ms
                    while rem > 0:
                        s = min(dt, rem)
                        sim.scan(s)
                        plant.update(sim, s)
                        rem -= s
                    self._send_json(_serialize_state(sim, plant))
                elif self.path == "/api/reset":
                    sim.reset()
                    plant.reset()
                    sim.scan(0)
                    self._send_json(_serialize_state(sim, plant))
                elif self.path == "/api/auto_plant":
                    plant.auto_plant = bool(body.get("enabled", True))
                    self._send_json(_serialize_state(sim, plant))
                elif self.path == "/api/test":
                    try:
                        sim.test()
                        sim.reset()
                        plant.reset()
                        sim.scan(0)
                        self._send_json({"ok": True, "state": _serialize_state(sim, plant)})
                    except Exception as exc:
                        self._send_json({"ok": False, "error": str(exc), "state": _serialize_state(sim, plant)})
                elif self.path == "/api/test_all":
                    passed = failed = 0
                    for cls in SIMULATIONS:
                        try:
                            s = cls()
                            s.test()
                            passed += 1
                        except Exception:
                            failed += 1
                    self._send_json({"passed": passed, "failed": failed, "total": len(SIMULATIONS)})
                else:
                    self.send_error(404)

    # Boş port bul (varsayılan 8765 doluysa sıradaki boş porta anında geç)
    server = None
    chosen_port = port
    for p in range(port, port + 50):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            chosen_port = p
            break
        except OSError:
            continue
    if server is None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        chosen_port = server.server_address[1]
    url = f"http://127.0.0.1:{chosen_port}"
    print(f"Siemens S7-1200 PLC Simülatörü başlatıldı: {url}")
    print("Durdurmak için Ctrl+C tuşlarına basın.")
    if open_browser:
        threading.Timer(0.35, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nSimülatör kapatıldı.")
    finally:
        server.server_close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Siemens S7-1200 PLC Simülatörü (65 Simülasyon — PDF s. 178-380)"
    )
    parser.add_argument("--cli", action="store_true", help="Etkileşimli terminal (CLI) modunu aç")
    parser.add_argument("--test", action="store_true", help="Tüm 65 simülasyonun otomatik testini çalıştır")
    parser.add_argument("--port", type=int, default=8765, help="Web arayüzü portu (varsayılan: 8765)")
    args = parser.parse_args()

    if args.test:
        rc = run_all_tests()
        # Tüm 65 simülasyon için Ladder JSON + SIM_META + PlantEngine doğrulaması
        plant = PlantEngine()
        for cls in SIMULATIONS:
            s = cls()
            s.scan(100)
            plant.reset()
            plant.update(s, 100)
            assert s.code in SIM_META, f"SIM_META eksik: {s.code}"
            rungs = build_ladder(s)
            assert isinstance(rungs, list) and len(rungs) >= 1, f"Boş ladder: {s.code}"
            _serialize_state(s, plant)
        print(f"LADDER + WEB API SERİLEŞTİRME: {len(SIMULATIONS)}/{len(SIMULATIONS)} PASS")
        return rc
    if args.cli:
        run_cli()
        return 0
    run_web(port=args.port, open_browser=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
