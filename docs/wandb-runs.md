# W&B — danh mục run đã xác minh

Project: https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif

| Run | Dữ liệu và protocol | ROC-AUC | Ghi chú |
|---|---|---:|---|
| [z86dyqji](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/z86dyqji) | Annthyroid, sklearn IsolationForest, holdout ngẫu nhiên, seed 42 | 0,821244 | Baseline offline, không phải thí nghiệm stationary trực tuyến của Phúc |
| [o0jdbf4s](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/o0jdbf4s) | Annthyroid, sklearn IsolationForest, holdout ngẫu nhiên, seed 42 | 0,821244 | Chạy lặp của cùng cấu hình, thời gian khác |
| [judihdbh](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/judihdbh) | Mammography, sklearn IsolationForest, holdout ngẫu nhiên, seed 42 | 0,862427 | Baseline offline |

Các run trên là những run đã hoàn tất có trong project khi rà soát ngày 19/11. Không dùng chúng làm link cho các kết quả được tạo bởi protocol hoặc code khác. Run INSECTS mới sẽ được thêm sau khi chạy và xác minh hoàn tất.

| [dqkrvfhm](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/dqkrvfhm) | INSECTS, OIF, 10 features, prequential, seed 0 | 0,735126 | Sơ bộ trước sửa warm-up; không dùng làm kết quả cuối |

## INSECTS — kết quả chính sau sửa warm-up

Các run dùng 10 đặc trưng, 5 seed, 32 cây, cửa sổ 2048; từng run có dự đoán và biểu đồ AUC. Xem bảng số liệu tại [drift-fixed-10.md](../results/drift-fixed-10.md).

- [asdifor_seed0](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/pqz5mwjq)
- [asdifor_seed1](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/8w9ds7kg)
- [asdifor_seed2](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/nijtz9s7)
- [asdifor_seed3](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/5b66rbfq)
- [asdifor_seed4](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/zkiiyp3g)
- [oif_seed0](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/lpprt64h)
- [oif_seed1](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/5nsp99kc)
- [oif_seed2](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/bkkazl0o)
- [oif_seed3](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/zrvo8y72)
- [oif_seed4](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/gq0qkj76)


## Bổ sung ngày21/11 — drift33 F4 và thí nghiệm3

- [Drift33:10run đã kiểm và upload](../results/drift33-f4.md),[manifest](../results/drift33-wandb-links.json).
- [Sweep cửa sổ:4run đã kiểm và upload](../results/window-sweep-f4-10.md),[manifest](../results/window-wandb-links.json).

## Thực nghiệm kiểm chứng Hạn chế 1 & 2 (Poster)

- **Hạn chế 1 (độ trễ phục hồi sau drift có kiểm soát, 120 run):** [run 073a1bb87b55f322](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/073a1bb87b55f322) · [báo cáo](../results/recovery-controlled.md) · [manifest](../results/limit1-wandb-links.json).
- **Hạn chế 2 (tách ảnh hưởng ω và δ qua 5 seed, 40 run):** [run 9e7457c42e510d2c](https://forge.coreweave.com/wandb/24122055-university-of-science-viet-nam-national-univer/intro-ml-oif/runs/9e7457c42e510d2c) · [báo cáo](../results/limit2-sweep.md) · [manifest](../results/limit2-wandb-links.json).
