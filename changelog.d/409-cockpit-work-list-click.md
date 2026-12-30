---
type: fix
scope: cockpit
issue: 409
---
- WORK 清單單擊不再被當成雙擊而直接換 pane：點擊只移動游標，0.4 秒內雙擊同一列才切換；點到已移除的列不再冒泡。首列（active pane）移除 ACTIVE 字樣、改以綠色 ● 標示並與其他列對齊，底部 panes 數量包含首列。
