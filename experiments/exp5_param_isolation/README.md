# exp5_param_isolation — Hạn chế 2: cô lập ảnh hưởng của ω, δ và η qua nhiều seed

Thí nghiệm mở rộng `exp3_window` để tách riêng ảnh hưởng của kích thước cửa sổ `ω`, giới hạn độ sâu `δ`,
và ngưỡng tách/gộp `η` trên nhiều seed:

1. **`omega_fixed_delta`**: sweep `ω ∈ {256, 512, 2048, 8192}`, `seed ∈ {0, 1, 2, 3, 4}`, giữ cố định
   `η = 32` và `δ = 3.0` (`max_depth = 3.0`, tương ứng mức chuẩn tại `ω = 2048, η = 32`).
2. **`omega_coupled_delta`**: sweep `ω ∈ {256, 512, 2048, 8192}`, `seed ∈ {0, 1, 2, 3, 4}`, giữ `η = 32`
   và để `δ = log_4(n_eff / η)` phụ thuộc `ω` như code gốc, để đối chiếu trực tiếp với `omega_fixed_delta`.
3. **`eta_fixed_delta`**: sweep `η ∈ {8, 16, 32, 64, 128}`, `seed ∈ {0, 1, 2, 3, 4}`, giữ cố định
   `ω = 2048` và `δ = 3.0`. (`η = 32` dùng lại trực tiếp kết quả `ω = 2048` của `omega_fixed_delta`.)

Giao thức giữ nguyên `exp2_drift` / `exp3_window`: INSECTS (212.514 mẫu, 10 đặc trưng đầu, giữ thứ tự thời gian),
32 cây, lô 100 mẫu, chấm trước học (bỏ lô đầu), đánh giá ROC-AUC / AP toàn luồng và cửa sổ trượt 5.000 mẫu (bước 1.000).

## Chạy (PowerShell, từ gốc repo)

```powershell
$env:PYTHONPATH = "src"
python experiments/exp5_param_isolation/run.py --jobs 12
python experiments/exp5_param_isolation/analyze.py
python experiments/exp5_param_isolation/plot.py
python experiments/exp5_param_isolation/upload_wandb.py
```
