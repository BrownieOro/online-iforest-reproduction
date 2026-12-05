# exp5_limit2_sweep — Hạn chế 2: tách ảnh hưởng của ω, δ và η qua nhiều seed

Câu hỏi: khi cố định giới hạn độ sâu δ = 3,0 (`log₄(2048/32)`), thay đổi kích thước cửa sổ ω
qua nhiều seed tác động như thế nào đến chất lượng trên INSECTS so với khi để δ phụ thuộc ω?
Và khi cố định ω = 2048, δ = 3,0, thay đổi ngưỡng tách/gộp η ảnh hưởng ra sao?

## Thiết lập

- Dữ liệu: `data/processed/insects.csv` (212.514 mẫu theo thứ tự gốc, 10 đặc trưng đầu).
- Protocol: lô 100, chấm trước khi học, bỏ lô đầu khởi động (212.414 mẫu đánh giá), 32 cây, seed 0–4.
- Ba lưới thực nghiệm:
  1. `omega_coupled`: ω ∈ {256, 512, 2048, 8192}, η = 32, δ = auto = `log₄(n/η)`.
  2. `omega_decoupled`: ω ∈ {256, 512, 2048, 8192}, η = 32, δ cố định = 3,0.
  3. `eta_decoupled`: ω = 2048, η ∈ {8, 16, 32, 64, 128}, δ cố định = 3,0.

## Chạy (PowerShell, từ gốc repo)

```powershell
$env:PYTHONPATH = "src"
$env:WANDB_MODE = "disabled"
python experiments/exp5_limit2_sweep/run.py --jobs 10
python experiments/exp5_limit2_sweep/analyze.py
python experiments/exp5_limit2_sweep/plot.py
python experiments/exp5_limit2_sweep/upload_wandb.py
```
