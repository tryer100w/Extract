import matplotlib.pyplot as plt

# ---------------------- 数据 ----------------------
# 来源:错误类型 × 错误数量统计表
error_types = ["少识别", "多识别", "识别错误"]
error_counts = [152, 78, 31]

total_errors = sum(error_counts)
print(f"错误总数: {total_errors}（少识别 {error_counts[0]} + 多识别 {error_counts[1]} + 识别错误 {error_counts[2]}）")

# ---------------------- 字体设置 -----------------------
plt.rcParams["font.family"] = ["SimHei", "WenQuanYi Micro Hei", "Heiti TC"]
plt.rcParams["axes.unicode_minus"] = False

# ---------------------- 绘制:错误类型饼图 ----------------------
fig, ax = plt.subplots(figsize=(9, 7), dpi=120)

# 颜色按优先级区分:少识别=最高(红),多识别/识别错误=中等(橙/黄)
colors = ["#D9534F", "#E0A33E", "#F0C674"]

wedges, texts, autotexts = ax.pie(
    error_counts,
    labels=None,                 # 标签统一放进图例
    autopct="%.1f%%",
    startangle=90,
    textprops={"fontsize": 14, "fontweight": "bold"},
    pctdistance=0.72,
    wedgeprops={"alpha": 0.85, "edgecolor": "white", "linewidth": 1.5},
    colors=colors,
)
ax.set_title("各错误类型数量占比", fontsize=18)
ax.axis("equal")

# 图例补充错误类型 + 数量 + 占比 + 优先级
legend_labels = [
    f"{t}  n={n}  ({n / total_errors * 100:.1f}%)  优先级:{pri}"
    for t, n, pri in zip(
        error_types,
        error_counts,
        ["最高", "中等", "中等"],
    )
]
ax.legend(
    wedges, legend_labels,
    title="错误类型 (数量 / 占比 / 优化优先级)",
    title_fontsize=12,
    fontsize=11,
    loc="center left",
    bbox_to_anchor=(1.02, 0.5),
)

fig.tight_layout()
fig.savefig("error_type_pie.png", bbox_inches="tight")
plt.show()