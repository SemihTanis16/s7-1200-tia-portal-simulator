# Siemens S7-1200 TIA Portal V19 PLC Simülatörü (65 Blok)

Programlanabilir Mantıksal Denetleyiciler (Bölüm 6–12) kapsamındaki **65 adet Siemens S7-1200 PLC** fonksiyon ve uygulama örneğinin, **TIA Portal V19** arayüzüyle hazırlanmış tek dosya, kurulumsuz, etkileşimli web simülatörüdür.

## Canlı Web Sürümü (GitHub Pages — PWA)
- **Tarayıcıdan aç / Uygulama olarak yükle:** [https://semihtanis16.github.io/s7-1200-tia-portal-simulator/](https://semihtanis16.github.io/s7-1200-tia-portal-simulator/)
- İnternet bağlantınız olmadığında da çevrimdışı çalışır; **internete bağlandığınızda güncellemeleri otomatik kontrol eder.**

## Öne Çıkan Özellikler
- **65 Doğrulanmış Blok (`65 / 65 PASS`):**
  - Bölüm 6: Zamanlama Fonksiyonları (`6.F1`–`6.F4`, `6.Ö1`–`6.Ö5`) — 9 blok
  - Bölüm 7: Sayma Fonksiyonları (`7.F1`–`7.F3`, `7.Ö1`–`7.Ö6`) — 9 blok
  - Bölüm 8: Karşılaştırıcılar ve Taşıma (`8.F1`–`8.F3`, `8.Ö1`–`8.Ö5`) — 8 blok
  - Bölüm 9: Matematik Fonksiyonları (`9.F1`–`9.F5`, `9.Ö1`–`9.Ö7`) — 12 blok
  - Bölüm 10: Veri Tiplerinin Dönüştürülmesi (`10.F1`–`10.F2`, `10.Ö1`) — 3 blok
  - Bölüm 11: Analog Değerlerin İşlenmesi (`11.Ö1`–`11.Ö4`) — 4 blok
  - Bölüm 12: PLC Uygulamaları (`12.Ö1`–`12.Ö20`) — 20 blok
- **TIA Portal Editör Sekmeleri:**
  - **LAD (Merdiven):** Online izleme (yeşil enerjili / mavi kesikli pasif hatlar), tıklanabilir kontaklar, `%75–%150` yakınlaştırma, daraltılabilir Network başlıkları ve tooltip’ler.
  - **SCL Kod:** Renklendirilmiş Siemens SCL görünümü ve tek tıkla kopyalama.
  - **PLC Tags:** Canlı değer gösteren adres tablosu ve **CSV İndir**.
- **Canlı Zamanlama Diyagramı (TIA Portal Trace):** Dijital/analog dalga formları, kanal aç/kapa, duraklat/temizle ve fare üzeri crosshair tooltip.
- **Canlı Parametre Düzenleme (`PT / PV`):** Zamanlayıcı sürelerini (`1s/3s/5s/10s` veya özel ms) ve sayıcı `PV` değerlerini çalışma anında değiştirme.
- **Adım Adım Öğrenme Rehberi & Tek Tıkla Otomatik Demo:** Her blokta Türkçe kullanım adımları ve zamanlamalı otomatik demo.
- **16 Animasyonlu HMI Fiziksel Sahne + Opsiyonel Otomatik Sensör:** Hidrolik pres, fırın kapısı, asansör, konveyör, kazan, trafik ışığı, tank, osiloskop vb.
- **Açık / Koyu Tema, `localStorage` Kalıcılık, Mobil Uyum ve Klavye Kısayolları** (`1–9`, `Space`, `R`, `M`, `D`, `F`, `Alt+↑/↓`, `?`).
- **v1.1.0 Yeni Araçlar:**
  - **🛠 Kendin Kur — Özel LAD Sandboksu:** Sıfırdan ağ/kontak/paralel OR dal/TON/TOF/TP/CTU/SR/bobin kurma, canlı çalıştırma, 3 hazır şablon ve JSON kaydet/yükle.
  - **📏 Trace `Δt` Ölçüm İmleçleri & PNG/CSV Dışa Aktarım:** İki dikey ölçüm imleciyle süre/frekans ölçümü ve grafik/veri indirme.
  - **🎓 İnteraktif Sınav Modu, İlerleme Takibi (`X/65`) & Favoriler:** Bölüm bazlı 24 tahmin sorusu, öğrenildi işaretleri ve proje ağacı filtreleri.
  - **⚡ Arıza Enjeksiyonu Laboratuvarı:** Herhangi bir dijital `%I/%Q` etiketine `Sürekli 0 / 1` arızası veya **rastgele gizli arıza** yerleştirerek teşhis pratiği.
  - **🖥 Tam Ekran Sunum Modu (`F`) & 🔊 Web Audio Röle/Alarm Sesleri:** Ders sunumları için sade tam ekran görünüm ve harici dosyasız röle/alarm ses efektleri.

## İnternete Bağlanınca Otomatik Güncelleme Nasıl Çalışır?
1. **Web / PWA Sürümü (Önerilen):** `sw.js` (Service Worker) ve `manifest.json` sayesinde uygulama cihazınıza kurulur ve internet yokken önbellekten açılır. İnternete bağlandığınızda (`online` olayı) arka planda GitHub’daki son sürüm denetlenir ve **✨ Yeni sürüm mevcut / hazır** şeridi ile tek tıkla güncellenir.
2. **Yerel Dosya (`tia_portal_plc.html`):** Bilgisayarınızda doğrudan çift tıklayarak açtığınızda da internete bağlıysa `version.json` üzerinden GitHub sürümünü kontrol eder; yeni sürüm varsa **⬇ Güncel HTML İndir** veya **🌐 Web Sürümü** seçeneklerini sunar.
3. **Yeni bir güncelleme yayınlamak için:** Repo üzerinde `version.json` içindeki `"version"` değerini ve `tia_portal_plc.html` / `index.html` içindeki `APP_VERSION` + `sw.js` içindeki `CACHE_NAME` değerlerini artırıp commit etmeniz yeterlidir.

## Dosyalar
- `index.html` / `tia_portal_plc.html`: Bağımsız HTML5/CSS/JS TIA Portal V19 simülatörü
- `sw.js`, `manifest.json`, `version.json`: Çevrimdışı PWA ve otomatik güncelleme dosyaları
- `plc_simulator.py`: Python referans sürümü (CLI + web sunucusu + 65 birim testi)

> Not: Kaynak ders PDF’i telif ve dosya boyutu nedeniyle repoya dahil edilmemiştir.
