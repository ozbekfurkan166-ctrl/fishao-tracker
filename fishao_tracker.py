import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import threading
import time
import csv
import re
import json
import os
from datetime import datetime
from urllib.request import Request, urlopen
from urllib.error import URLError
from html.parser import HTMLParser

# Ekran yakalama ve OCR kütüphaneleri kontrolü
OCR_AVAILABLE = False
try:
    import mss
    import pytesseract
    from PIL import Image, ImageOps, ImageEnhance
    OCR_AVAILABLE = True
except ImportError:
    pass

# fishao.net/wiki/market HTML tablo ayrıştırıcı (Ekstra kütüphane gerektirmez)
class FishaoMarketParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_td = False
        self.current_row = []
        self.current_cell = ""
        self.rows = []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.current_row = []
        elif tag == "td":
            self.in_td = True
            self.current_cell = ""

    def handle_data(self, data):
        if self.in_td:
            self.current_cell += data

    def handle_endtag(self, tag):
        if tag == "td":
            self.in_td = False
            self.current_row.append(self.current_cell.strip())
        elif tag == "tr" and len(self.current_row) >= 4:
            self.rows.append(self.current_row)

class FishaoTrackerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("FISHAO Fish Tracker v1.0")
        self.root.geometry("950x620")
        self.root.configure(bg="#121418")

        self.market_data = {}
        self.catches = []
        self.total_xp = 0
        self.total_coins = 0
        self.total_count = 0
        self.tracking = False
        self.scan_region = None
        self.last_logged_fish = ""
        self.last_logged_time = 0

        self.setup_styles()
        self.build_ui()
        self.load_saved_region()

        threading.Thread(target=self.fetch_market_prices, daemon=True).start()

    def setup_styles(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview",
                        background="#1c2026",
                        foreground="#e6edf3",
                        fieldbackground="#1c2026",
                        rowheight=28,
                        font=("Segoe UI", 9))
        style.configure("Treeview.Heading",
                        background="#252a33",
                        foreground="#58a6ff",
                        font=("Segoe UI", 9, "bold"),
                        relief="flat")
        style.map("Treeview", background=[("selected", "#1f6feb")])

    def build_ui(self):
        header = tk.Frame(self.root, bg="#181b21", pady=10, padx=16)
        header.pack(fill="x")

        tk.Label(header, text="FISHAO FISH TRACKER", bg="#181b21", fg="#58a6ff",
                 font=("Segoe UI", 14, "bold")).pack(side="left")

        self.market_status_lbl = tk.Label(header, text="Market fiyatları yükleniyor...",
                                          bg="#181b21", fg="#8b949e", font=("Segoe UI", 9))
        self.market_status_lbl.pack(side="right")

        stats_frame = tk.Frame(self.root, bg="#121418", pady=10, padx=16)
        stats_frame.pack(fill="x")

        self.card_count = self.create_stat_card(stats_frame, "TOPLAM BALIK", "0", "#3fb950")
        self.card_xp = self.create_stat_card(stats_frame, "TOPLAM XP", "0", "#d29922")
        self.card_coins = self.create_stat_card(stats_frame, "TAHMİNİ DEĞER (FC/COIN)", "0", "#58a6ff")
        self.card_rate = self.create_stat_card(stats_frame, "SAATLİK HIZ", "0 balık/saat", "#bc8cff")

        ctrl_frame = tk.Frame(self.root, bg="#121418", pady=4, padx=16)
        ctrl_frame.pack(fill="x")

        btn_cfg = {"font": ("Segoe UI", 9, "bold"), "relief": "flat", "padx": 12, "pady": 6, "cursor": "hand2"}

        self.btn_region = tk.Button(ctrl_frame, text="Ekran Bölgesi Seç", bg="#252a33", fg="#e6edf3",
                                    command=self.select_region_overlay, **btn_cfg)
        self.btn_region.pack(side="left", padx=(0, 8))

        self.btn_toggle = tk.Button(ctrl_frame, text="Taramayı Başlat", bg="#238636", fg="white",
                                    command=self.toggle_tracking, **btn_cfg)
        self.btn_toggle.pack(side="left", padx=(0, 8))

        self.btn_refresh = tk.Button(ctrl_frame, text="Fiyatları Güncelle", bg="#1f6feb", fg="white",
                                     command=lambda: threading.Thread(target=self.fetch_market_prices, daemon=True).start(), **btn_cfg)
        self.btn_refresh.pack(side="left", padx=(0, 8))

        self.btn_export = tk.Button(ctrl_frame, text="CSV Dışa Aktar", bg="#252a33", fg="#e6edf3",
                                    command=self.export_csv, **btn_cfg)
        self.btn_export.pack(side="right")

        self.btn_clear = tk.Button(ctrl_frame, text="Temizle", bg="#3d1f21", fg="#f85149",
                                   command=self.clear_log, **btn_cfg)
        self.btn_clear.pack(side="right", padx=(0, 8))

        manual_frame = tk.Frame(self.root, bg="#181b21", pady=6, padx=16)
        manual_frame.pack(fill="x", padx=16, pady=(6, 4))

        tk.Label(manual_frame, text="Manuel Ekle / Test:", bg="#181b21", fg="#8b949e", font=("Segoe UI", 8)).pack(side="left", padx=(0, 6))
        self.entry_name = tk.Entry(manual_frame, bg="#0d1117", fg="#e6edf3", insertbackground="white", width=22, relief="flat")
        self.entry_name.insert(0, "Peacock Bass")
        self.entry_name.pack(side="left", padx=4)

        self.combo_stars = ttk.Combobox(manual_frame, values=["1★", "2★", "3★", "4★", "5★"], width=4, state="readonly")
        self.combo_stars.set("3★")
        self.combo_stars.pack(side="left", padx=4)

        self.entry_xp = tk.Entry(manual_frame, bg="#0d1117", fg="#e6edf3", insertbackground="white", width=6, relief="flat")
        self.entry_xp.insert(0, "45")
        self.entry_xp.pack(side="left", padx=4)

        self.entry_len = tk.Entry(manual_frame, bg="#0d1117", fg="#e6edf3", insertbackground="white", width=7, relief="flat")
        self.entry_len.insert(0, "38 cm")
        self.entry_len.pack(side="left", padx=4)

        self.var_shiny = tk.BooleanVar()
        tk.Checkbutton(manual_frame, text="Shiny", variable=self.var_shiny, bg="#181b21", fg="#e3b341",
                       selectcolor="#0d1117", activebackground="#181b21").pack(side="left", padx=6)

        tk.Button(manual_frame, text="+ Ekle", bg="#238636", fg="white", relief="flat", padx=8,
                  command=self.manual_add).pack(side="left", padx=4)

        table_frame = tk.Frame(self.root, bg="#121418", padx=16, pady=6)
        table_frame.pack(fill="both", expand=True)

        columns = ("time", "name", "stars", "length", "xp", "price", "shiny_price", "trend", "shiny")
        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings")

        headers = {
            "time": ("Saat", 70),
            "name": ("Balık Adı", 190),
            "stars": ("Yıldız", 65),
            "length": ("Boy", 75),
            "xp": ("XP", 65),
            "price": ("Site Fiyatı", 85),
            "shiny_price": ("Shiny Fiyatı", 90),
            "trend": ("Değişim", 80),
            "shiny": ("Shiny?", 60),
        }
        for col, (text, width) in headers.items():
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor="center" if col != "name" else "w")

        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        ocr_note = "OCR Motoru: Hazır (mss + pytesseract)" if OCR_AVAILABLE else "OCR eksik: 'pip install mss pytesseract pillow' çalıştırın"
        self.status_bar = tk.Label(self.root, text=f"Durum: Beklemede | {ocr_note}",
                                   bg="#181b21", fg="#8b949e", anchor="w", padx=16, pady=5, font=("Segoe UI", 8))
        self.status_bar.pack(fill="x", side="bottom")

    def create_stat_card(self, parent, title, value, color):
        card = tk.Frame(parent, bg="#1c2026", padx=14, pady=10, highlightthickness=1, highlightbackground="#30363d")
        card.pack(side="left", fill="x", expand=True, padx=4)
        tk.Label(card, text=title, bg="#1c2026", fg="#8b949e", font=("Segoe UI", 8, "bold")).pack(anchor="w")
        lbl = tk.Label(card, text=value, bg="#1c2026", fg=color, font=("Segoe UI", 14, "bold"))
        lbl.pack(anchor="w", pady=(2, 0))
        return lbl

    def fetch_market_prices(self):
        try:
            url = "https://www.fishao.net/wiki/market"
            req = Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
            with urlopen(req, timeout=10) as resp:
                html = resp.read().decode("utf-8", errors="ignore")

            parser = FishaoMarketParser()
            parser.feed(html)

            parsed_count = 0
            temp_data = {}
            for row in parser.rows:
                name = row[0].strip()
                if not name or name.lower() == "fish":
                    continue
                price = int(re.sub(r"[^\d]", "", row[1]) or 0)
                trend = row[2].strip()
                shiny_price = int(re.sub(r"[^\d]", "", row[3]) or 0)
                temp_data[name.lower()] = {
                    "name": name,
                    "price": price,
                    "trend": trend,
                    "shiny_price": shiny_price
                }
                parsed_count += 1

            self.market_data = temp_data
            self.root.after(0, lambda: self.market_status_lbl.config(
                text=f"{parsed_count} balığın güncel fiyatı yüklendi ({datetime.now().strftime('%H:%M')})",
                fg="#3fb950"
            ))
        except (URLError, Exception):
            self.root.after(0, lambda: self.market_status_lbl.config(
                text="Market bağlantısı kurulamadı (Offline mod)", fg="#d29922"
            ))

    def select_region_overlay(self):
        overlay = tk.Toplevel(self.root)
        overlay.attributes("-fullscreen", True)
        overlay.attributes("-alpha", 0.3)
        overlay.configure(bg="black")
        overlay.attributes("-topmost", True)

        canvas = tk.Canvas(overlay, cursor="cross", bg="black", highlightthickness=0)
        canvas.pack(fill="both", expand=True)

        tk.Label(overlay, text="Oyun içi balık yakalama penceresini fare ile sürükleyip seçin (İptal için ESC)",
                 bg="#1f6feb", fg="white", font=("Segoe UI", 11, "bold"), padx=12, pady=6).place(relx=0.5, rely=0.05, anchor="center")

        start_x = start_y = 0
        rect_id = None

        def on_press(event):
            nonlocal start_x, start_y, rect_id
            start_x, start_y = event.x, event.y
            rect_id = canvas.create_rectangle(start_x, start_y, start_x, start_y, outline="#00ff88", width=3)

        def on_drag(event):
            if rect_id:
                canvas.coords(rect_id, start_x, start_y, event.x, event.y)

        def on_release(event):
            x1, y1 = min(start_x, event.x), min(start_y, event.y)
            x2, y2 = max(start_x, event.x), max(start_y, event.y)
            overlay.destroy()
            if (x2 - x1) > 20 and (y2 - y1) > 20:
                self.scan_region = {"left": x1, "top": y1, "width": x2 - x1, "height": y2 - y1}
                with open("region_config.json", "w") as f:
                    json.dump(self.scan_region, f)
                self.status_bar.config(text=f"Bölge kaydedildi: {x2-x1}x{y2-y1} px (x:{x1}, y:{y1})")

        overlay.bind("<Escape>", lambda e: overlay.destroy())
        canvas.bind("<ButtonPress-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_release)

    def load_saved_region(self):
        if os.path.exists("region_config.json"):
            try:
                with open("region_config.json", "r") as f:
                    self.scan_region = json.load(f)
            except Exception:
                pass

    def toggle_tracking(self):
        if not OCR_AVAILABLE:
            messagebox.showerror("Eksik Kütüphane", "Ekran okumak için lütfen şu komutu çalıştırın:

pip install mss pytesseract pillow

Ayrıca Tesseract OCR kurulu olmalıdır.")
            return
        if not self.scan_region:
            messagebox.showwarning("Bölge Seçilmedi", "Önce 'Ekran Bölgesi Seç' butonuna tıklayıp balık penceresinin çıktığı alanı seçin.")
            return

        self.tracking = not self.tracking
        if self.tracking:
            self.btn_toggle.config(text="Taramayı Durdur", bg="#da3633")
            self.status_bar.config(text="Durum: Ekran taranıyor... (Sadece salt-okunur görüntü analizi)")
            threading.Thread(target=self.ocr_loop, daemon=True).start()
        else:
            self.btn_toggle.config(text="Taramayı Başlat", bg="#238636")
            self.status_bar.config(text="Durum: Durduruldu.")

    def ocr_loop(self):
        with mss.mss() as sct:
            while self.tracking:
                try:
                    shot = sct.grab(self.scan_region)
                    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
                    gray = ImageOps.grayscale(img)
                    enhanced = ImageEnhance.Contrast(gray).enhance(2.0)
                    text = pytesseract.image_to_string(enhanced, config="--psm 6")
                    self.parse_and_log_ocr(text)
                except Exception as e:
                    self.root.after(0, lambda err=e: self.status_bar.config(text=f"OCR Hatası: {err}"))
                time.sleep(1.5)

    def parse_and_log_ocr(self, text):
        if not text or len(text.strip()) < 3:
            return
        text_lower = text.lower()

        matched_fish = None
        for key, data in self.market_data.items():
            if len(key) >= 4 and key in text_lower:
                matched_fish = data
                break

        if not matched_fish:
            return

        now = time.time()
        if matched_fish["name"] == self.last_logged_fish and (now - self.last_logged_time) < 6:
            return

        self.last_logged_fish = matched_fish["name"]
        self.last_logged_time = now

        xp_match = re.search(r"(\d+)\s*xp", text_lower)
        xp_val = int(xp_match.group(1)) if xp_match else 0

        len_match = re.search(r"(\d+)\s*cm", text_lower)
        len_val = f"{len_match.group(1)} cm" if len_match else "-"

        star_count = text.count("★")
        stars_str = f"{min(star_count, 5)}★" if star_count > 0 else "-"

        is_shiny = "shiny" in text_lower
        self.root.after(0, lambda: self.add_catch(matched_fish["name"], stars_str, len_val, xp_val, is_shiny))

    def manual_add(self):
        name = self.entry_name.get().strip()
        if not name:
            return
        stars = self.combo_stars.get()
        try:
            xp = int(self.entry_xp.get().strip() or 0)
        except ValueError:
            xp = 0
        length = self.entry_len.get().strip() or "-"
        is_shiny = self.var_shiny.get()
        self.add_catch(name, stars, length, xp, is_shiny)

    def add_catch(self, name, stars, length, xp, is_shiny):
        now_str = datetime.now().strftime("%H:%M:%S")
        m_info = self.market_data.get(name.lower(), {"price": 0, "shiny_price": 0, "trend": "-"})

        base_price = m_info["price"]
        shiny_price = m_info["shiny_price"]
        effective_price = shiny_price if (is_shiny and shiny_price > 0) else base_price
        trend = m_info["trend"]

        self.total_count += 1
        self.total_xp += xp
        self.total_coins += effective_price

        record = (now_str, name, stars, length, xp, base_price or "-", shiny_price or "-", trend, "Evet" if is_shiny else "Hayır")
        self.catches.append(record)
        self.tree.insert("", 0, values=record)

        self.update_stats()

    def update_stats(self):
        self.card_count.config(text=str(self.total_count))
        self.card_xp.config(text=f"{self.total_xp:,}")
        self.card_coins.config(text=f"{self.total_coins:,}")
        if self.total_count > 1:
            self.card_rate.config(text=f"Aktif ({self.total_count} kayıt)")

    def export_csv(self):
        if not self.catches:
            messagebox.showinfo("Boş Liste", "Dışa aktarılacak kayıt yok.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV Files", "*.csv")])
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["Saat", "Balık Adı", "Yıldız", "Boy", "XP", "Normal Fiyat", "Shiny Fiyatı", "Trend", "Shiny"])
            writer.writerows(self.catches)
        messagebox.showinfo("Başarılı", f"Veriler kaydedildi:
{path}")

    def clear_log(self):
        self.catches.clear()
        self.total_count = 0
        self.total_xp = 0
        self.total_coins = 0
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.update_stats()

if __name__ == "__main__":
    root = tk.Tk()
    app = FishaoTrackerApp(root)
    root.mainloop()
