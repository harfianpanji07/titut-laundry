"""Putra Laundry - Sistem Informasi Manajemen Laundry (Flask)."""
import math
from datetime import datetime
from functools import wraps

from flask import (Flask, abort, flash, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash

from db import close_db, execute, query_all, query_one

app = Flask(__name__)
app.config.from_object("config")
app.teardown_appcontext(close_db)


# ---------------------------------------------------------------- util
@app.template_filter("rupiah")
def rupiah(value):
    try:
        return "Rp {:,.0f}".format(float(value or 0)).replace(",", ".")
    except (TypeError, ValueError):
        return "Rp 0"


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def owner_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("role") != "owner":
            abort(403)
        return view(*args, **kwargs)
    return login_required(wrapped)


def pegawai_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("role") != "pegawai":
            abort(403)
        return view(*args, **kwargs)
    return login_required(wrapped)


def ensure_transaksi_tables():
    """Memastikan tabel transaksi & detail_transaksi tersedia di MySQL."""
    execute("""
        CREATE TABLE IF NOT EXISTS transaksi (
            id INT AUTO_INCREMENT PRIMARY KEY,
            kode_transaksi VARCHAR(30) NOT NULL,
            pelanggan_id INT NOT NULL,
            user_id INT NOT NULL,
            tanggal_masuk DATETIME DEFAULT CURRENT_TIMESTAMP,
            estimasi_selesai DATETIME NULL,
            total_harga DECIMAL(12,2) NOT NULL DEFAULT 0,
            status_bayar VARCHAR(30) NOT NULL DEFAULT 'Belum Lunas',
            metode_bayar VARCHAR(30) NULL,
            status_cucian VARCHAR(30) NOT NULL DEFAULT 'Proses',
            catatan TEXT NULL
        )
    """)
    execute("""
        CREATE TABLE IF NOT EXISTS detail_transaksi (
            id INT AUTO_INCREMENT PRIMARY KEY,
            transaksi_id INT NOT NULL,
            layanan_id INT NOT NULL,
            qty DECIMAL(8,2) NOT NULL DEFAULT 1,
            harga_satuan DECIMAL(12,2) NOT NULL DEFAULT 0,
            subtotal DECIMAL(12,2) NOT NULL DEFAULT 0
        )
    """)


# ---------------------------------------------------------------- auth (US-01)
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = query_one(
            "SELECT id, nama, username, password_hash, role "
            "FROM users WHERE username = %s AND aktif = 1", (username,))
        try:
            ok = bool(user) and check_password_hash(user["password_hash"], password)
        except ValueError:
            ok = False
        if ok:
            session.clear()
            session["user_id"] = user["id"]
            session["nama"] = user["nama"]
            session["role"] = user["role"]
            return redirect(url_for("dashboard"))
        flash("Username atau password salah.", "danger")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------- dashboard (US-13, US-10)
@app.route("/")
@login_required
def dashboard():
    ringkasan = query_one("SELECT * FROM v_dashboard") if session["role"] == "owner" else None
    antrian = query_all("SELECT * FROM v_antrian_pekerjaan LIMIT 20")
    reminder = query_all("SELECT * FROM v_reminder_selesai ORDER BY tanggal_selesai")
    return render_template("dashboard.html", ringkasan=ringkasan,
                           antrian=antrian, reminder=reminder)


# ---------------------------------------------------------------- pelanggan (US-02)
@app.route("/pelanggan")
@login_required
def pelanggan_list():
    q = request.args.get("q", "").strip()
    rows = query_all(
        "SELECT id, nama, no_whatsapp, alamat, is_member FROM pelanggan "
        "WHERE nama LIKE %s OR no_whatsapp LIKE %s ORDER BY nama LIMIT 100",
        (f"%{q}%", f"%{q}%"))
    return render_template("pelanggan_list.html", rows=rows, q=q)


@app.route("/pelanggan/tambah", methods=["GET", "POST"])
@login_required
def pelanggan_tambah():
    if request.method == "POST":
        nama = request.form.get("nama", "").strip()
        wa = request.form.get("no_whatsapp", "").strip()
        if not nama or not wa:
            flash("Nama dan nomor WhatsApp wajib diisi.", "danger")
        else:
            execute(
                "INSERT INTO pelanggan (nama, no_whatsapp, alamat, is_member) "
                "VALUES (%s, %s, %s, %s)",
                (nama, wa, request.form.get("alamat", "").strip() or None,
                 1 if request.form.get("is_member") else 0))
            flash("Pelanggan berhasil ditambahkan.", "success")
            return redirect(url_for("pelanggan_list"))
    return render_template("pelanggan_form.html", p=None)


@app.route("/pelanggan/<int:pid>/ubah", methods=["GET", "POST"])
@login_required
def pelanggan_ubah(pid):
    p = query_one("SELECT * FROM pelanggan WHERE id = %s", (pid,))
    if not p:
        abort(404)
    if request.method == "POST":
        nama = request.form.get("nama", "").strip()
        wa = request.form.get("no_whatsapp", "").strip()
        if not nama or not wa:
            flash("Nama dan nomor WhatsApp wajib diisi.", "danger")
        else:
            execute(
                "UPDATE pelanggan SET nama=%s, no_whatsapp=%s, alamat=%s, is_member=%s "
                "WHERE id=%s",
                (nama, wa, request.form.get("alamat", "").strip() or None,
                 1 if request.form.get("is_member") else 0, pid))
            flash("Data pelanggan diperbarui.", "success")
            return redirect(url_for("pelanggan_list"))
    return render_template("pelanggan_form.html", p=p)


# ---------------------------------------------------------------- layanan & tarif (US-03: lihat semua, ubah khusus pegawai)
@app.route("/layanan")
@login_required
def layanan_list():
    rows = query_all("SELECT * FROM layanan ORDER BY nama_layanan")
    return render_template("layanan_list.html", rows=rows)


@app.route("/layanan/tambah", methods=["GET", "POST"])
@pegawai_required
def layanan_tambah():
    if request.method == "POST":
        try:
            nama = request.form["nama_layanan"].strip()
            tarif = float(request.form["tarif_per_kg"])
            jam = int(request.form["estimasi_jam"])
            if not nama or not math.isfinite(tarif) or tarif < 0 or jam < 0:
                raise ValueError
        except (KeyError, ValueError):
            flash("Isi nama, tarif, dan estimasi jam dengan benar.", "danger")
        else:
            execute("INSERT INTO layanan (nama_layanan, tarif_per_kg, estimasi_jam) "
                    "VALUES (%s, %s, %s)", (nama, tarif, jam))
            flash("Layanan ditambahkan.", "success")
            return redirect(url_for("layanan_list"))
    return render_template("layanan_form.html", l=None)


@app.route("/layanan/<int:lid>/ubah", methods=["GET", "POST"])
@pegawai_required
def layanan_ubah(lid):
    l = query_one("SELECT * FROM layanan WHERE id = %s", (lid,))
    if not l:
        abort(404)
    if request.method == "POST":
        try:
            nama = request.form["nama_layanan"].strip()
            tarif = float(request.form["tarif_per_kg"])
            jam = int(request.form["estimasi_jam"])
            if not nama or not math.isfinite(tarif) or tarif < 0 or jam < 0:
                raise ValueError
        except (KeyError, ValueError):
            flash("Isi nama, tarif, dan estimasi jam dengan benar.", "danger")
        else:
            execute("UPDATE layanan SET nama_layanan=%s, tarif_per_kg=%s, estimasi_jam=%s, "
                    "aktif=%s WHERE id=%s",
                    (nama, tarif, jam, 1 if request.form.get("aktif") else 0, lid))
            flash("Layanan diperbarui.", "success")
            return redirect(url_for("layanan_list"))
    return render_template("layanan_form.html", l=l)


# ---------------------------------------------------------------- transaksi & nota (Sprint 2)
@app.route("/transaksi/baru", methods=["GET", "POST"])
@pegawai_required
def transaksi_baru():
    ensure_transaksi_tables()
    if request.method == "POST":
        pelanggan_id = request.form.get("pelanggan_id")
        estimasi_selesai = request.form.get("estimasi_selesai") or None
        layanan_ids = request.form.getlist("layanan_id[]")
        qtys = request.form.getlist("qty[]")
        catatan = request.form.get("catatan", "").strip() or None
        status_bayar = request.form.get("status_bayar", "Belum Lunas")
        metode_bayar = request.form.get("metode_bayar") if status_bayar == "Lunas" else None

        if not pelanggan_id or not layanan_ids:
            flash("Pilih pelanggan dan minimal satu layanan.", "danger")
        else:
            items_valid = []
            total_harga = 0.0
            for lid, q in zip(layanan_ids, qtys):
                if not lid:
                    continue
                layanan = query_one("SELECT id, tarif_per_kg FROM layanan WHERE id = %s", (lid,))
                qty_val = float(q or 0)
                if layanan and qty_val > 0:
                    harga = float(layanan["tarif_per_kg"])
                    subtotal = harga * qty_val
                    total_harga += subtotal
                    items_valid.append((layanan["id"], qty_val, harga, subtotal))

            if not items_valid:
                flash("Layanan atau berat cucian tidak valid.", "danger")
            else:
                kode = "TRX-" + datetime.now().strftime("%Y%m%d%H%M%S")
                execute(
                    "INSERT INTO transaksi (kode_transaksi, pelanggan_id, user_id, "
                    "estimasi_selesai, total_harga, status_bayar, metode_bayar, catatan) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    (kode, pelanggan_id, session["user_id"], estimasi_selesai,
                     total_harga, status_bayar, metode_bayar, catatan)
                )
                trx = query_one("SELECT id FROM transaksi WHERE kode_transaksi = %s", (kode,))
                for lid, qty_val, harga, subtotal in items_valid:
                    execute(
                        "INSERT INTO detail_transaksi (transaksi_id, layanan_id, qty, "
                        "harga_satuan, subtotal) VALUES (%s, %s, %s, %s, %s)",
                        (trx["id"], lid, qty_val, harga, subtotal)
                    )
                flash("Transaksi berhasil disimpan!", "success")
                return redirect(url_for("nota_transaksi", tid=trx["id"]))

    pelanggan = query_all("SELECT id, nama, no_whatsapp, alamat FROM pelanggan ORDER BY nama")
    layanan = query_all("SELECT id, nama_layanan, tarif_per_kg FROM layanan WHERE aktif = 1 ORDER BY nama_layanan")
    return render_template("transaksi_baru.html", pelanggan_list=pelanggan, layanan_list=layanan)


@app.route("/transaksi/<int:tid>/nota")
@login_required
def nota_transaksi(tid):
    ensure_transaksi_tables()
    trx = query_one("""
        SELECT t.*, p.nama AS nama_pelanggan, p.no_whatsapp AS no_hp, u.nama AS nama_kasir
        FROM transaksi t
        JOIN pelanggan p ON t.pelanggan_id = p.id
        LEFT JOIN users u ON t.user_id = u.id
        WHERE t.id = %s
    """, (tid,))
    if not trx:
        abort(404)

    items = query_all("""
        SELECT dt.*, l.nama_layanan, 'kg' AS satuan
        FROM detail_transaksi dt
        JOIN layanan l ON dt.layanan_id = l.id
        WHERE dt.transaksi_id = %s
    """, (tid,))
    return render_template("nota.html", transaksi=trx, detail_items=items)


@app.errorhandler(403)
def forbidden(e):
    return render_template("error.html", kode=403, pesan="Anda tidak memiliki akses ke halaman ini."), 403


@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", kode=404, pesan="Halaman tidak ditemukan."), 404


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)