# exp4_recovery — Hạn chế 1: độ trễ phục hồi sau drift có kiểm soát

Câu hỏi: sau một drift đột ngột, OIF cần bao nhiêu mẫu để chất lượng phát hiện trở lại mức tham chiếu, và con số này
có tỉ lệ với kích thước cửa sổ ω không?

## Thiết kế (chốt trước khi chạy)

- Luồng học sạch, d = 2: 2,5ω mẫu từ A = N(0, I), rồi 2,5ω mẫu từ B = N(μ, I), ‖μ‖ = 6.
- Tập đánh giá cố định, không bao giờ được học: 250 mẫu bình thường + 250 mẫu bất thường, chấm bằng `score_samples`
  (không đổi trạng thái rừng) sau mỗi khối ω/16 mẫu; tổng cộng 41 điểm kiểm tra, j = 0 … 2,5ω.
  - `s2_swap` (đảo vai, kịch bản chính): sau drift, mẫu kiểu A trở thành bất thường.
  - `s1_shift` (đối chứng): bất thường lấy đều trong hộp bao, cách cả hai tâm ít nhất 4.
- Mô hình: `oif` (OIF của nhóm, `src/oif` không sửa), `oif_reset` (OIF mới khởi tạo tại mốc drift, là oracle biết
  trước mốc), `asdifor` (`SlidingIForest` của `exp2_drift/run.py`, ψ = 256).
- Tham số: 32 cây, η = 32, ω ∈ {256, 512, 1024, 2048}. Seed: luồng `default_rng([seed, 1])`, tập đánh giá
  `default_rng([seed, 2])`, forest `seed`.
- D_rec: j nhỏ nhất có AUC ≥ AUC_ref − 0,02 tại j và tại 2 điểm kế tiếp. AUC_ref là trung vị AUC của `oif_reset`
  (với asdIFOR thì lấy của chính nó) tại j ∈ [1,5ω; 2,5ω]. Không phục hồi trong 2,5ω thì ghi là kiểm duyệt.

## Chạy (PowerShell, từ gốc repo)

```powershell
$env:PYTHONPATH = "src"
# P0: S2 × {oif, oif_reset} × 4 ω × 5 seed
python experiments/exp4_recovery/run.py --jobs 8
# P1, P2: thêm asdIFOR và kịch bản S1 (run đã xong được bỏ qua)
python experiments/exp4_recovery/run.py --scenarios s2_swap s1_shift --models oif oif_reset asdifor --jobs 8
python experiments/exp4_recovery/analyze.py   # -> results/recovery-controlled.csv, .md
python experiments/exp4_recovery/plot.py      # -> figures/recovery_auc_*.png, figures/recovery_delay_*.png
```

Kết quả thô theo Contract C5: `results/raw/limit1/<kịch bản>/<mô hình>_w<ω>_seed<s>/` gồm `config.json`,
`predictions.csv`, `metrics.json` (`results/raw/` bị Git bỏ qua). Muốn ghi lên W&B thì đặt `WANDB_MODE=offline`
hoặc `online` và cài extra `wandb`; mặc định là `disabled`.

Thời gian trong `metrics.json` là thời gian thực khi chạy song song, nên không dùng để so tốc độ giữa các mô hình.
