/* 2026-12-11 精简：只保留界面实际用到的图标（原 448 项 → 24 项）。
   加图标：在 ICON_BODIES 里补一条，名字与 icon() 调用 / KIND_ICON 一致。 */

export const ICON_BODIES = {
  "more-horizontal": "<circle cx=\"6\" cy=\"12\" r=\"1.3\" fill=\"currentColor\" stroke=\"none\" /><circle cx=\"12\" cy=\"12\" r=\"1.3\" fill=\"currentColor\" stroke=\"none\" /><circle cx=\"18\" cy=\"12\" r=\"1.3\" fill=\"currentColor\" stroke=\"none\" />",
  "chevrons-left": "<path d=\"M11 6l-6 6 6 6\" /><path d=\"M18 6l-6 6 6 6\" />",
  "chevrons-right": "<path d=\"M6 6l6 6-6 6\" /><path d=\"M13 6l6 6-6 6\" />",
  "arrow-left": "<line x1=\"20\" y1=\"12\" x2=\"5\" y2=\"12\" /><path d=\"M11 6l-6 6 6 6\" />",
  "refresh": "<path d=\"M19.5 12a7.5 7.5 0 1 1-2.2-5.3L19.5 8.5\" /><path d=\"M19.5 4v4.5h-4.5\" />",
  "close": "<line x1=\"6\" y1=\"6\" x2=\"18\" y2=\"18\" /><line x1=\"18\" y1=\"6\" x2=\"6\" y2=\"18\" />",
  "plus": "<line x1=\"12\" y1=\"5\" x2=\"12\" y2=\"19\" /><line x1=\"5\" y1=\"12\" x2=\"19\" y2=\"12\" />",
  "check": "<path d=\"M5 12.5l4.5 4.5L19 7.5\" />",
  "chat": "<rect x=\"4\" y=\"4\" width=\"16\" height=\"11\" rx=\"2.5\" /><path d=\"M8 15v4.5L12.5 15\" />",
  "attach": "<path d=\"M20 11.5 12.3 19.2a5 5 0 0 1-7.1-7.1l8-8a3.4 3.4 0 0 1 4.8 4.8l-7.6 7.6a1.8 1.8 0 0 1-2.5-2.5l7-7\" />",
  "sparkle": "<path d=\"M12 3.5l1.8 5.2 5.2 1.8-5.2 1.8L12 17.5l-1.8-5.2L5 10.5l5.2-1.8z\" /><path d=\"M18.5 15.5l.7 2 2 .7-2 .7-.7 2-.7-2-2-.7 2-.7z\" />",
  "brain": "<path d=\"M12 6.5V19\" /><path d=\"M12 6.5a3 3 0 0 0-5.6 1.2A3 3 0 0 0 5 13a3 3 0 0 0 2.5 4.5A2.5 2.5 0 0 0 12 19\" /><path d=\"M12 6.5a3 3 0 0 1 5.6 1.2A3 3 0 0 1 19 13a3 3 0 0 1-2.5 4.5A2.5 2.5 0 0 1 12 19\" />",
  "terminal": "<rect x=\"3\" y=\"4.5\" width=\"18\" height=\"15\" rx=\"2.5\" /><path d=\"M7.5 9.5 10.5 12l-3 2.5\" /><line x1=\"12.5\" y1=\"15\" x2=\"16.5\" y2=\"15\" />",
  "file-text": "<path d=\"M6 3.5h7.5L19 9v10.5a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1v-15a1 1 0 0 1 1-1z\" /><path d=\"M13.5 3.5V9H19\" /><line x1=\"8.5\" y1=\"13\" x2=\"15.5\" y2=\"13\" /><line x1=\"8.5\" y1=\"16.5\" x2=\"13.5\" y2=\"16.5\" />",
  "folder-plus": "<path d=\"M3.5 7a2 2 0 0 1 2-2h3.8l2 2.5H18.5a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z\" /><line x1=\"12\" y1=\"11\" x2=\"12\" y2=\"17\" /><line x1=\"9\" y1=\"14\" x2=\"15\" y2=\"14\" />",
  "list": "<line x1=\"8\" y1=\"7\" x2=\"20\" y2=\"7\" /><line x1=\"8\" y1=\"12\" x2=\"20\" y2=\"12\" /><line x1=\"8\" y1=\"17\" x2=\"20\" y2=\"17\" /><circle cx=\"4.5\" cy=\"7\" r=\"1.1\" fill=\"currentColor\" stroke=\"none\" /><circle cx=\"4.5\" cy=\"12\" r=\"1.1\" fill=\"currentColor\" stroke=\"none\" /><circle cx=\"4.5\" cy=\"17\" r=\"1.1\" fill=\"currentColor\" stroke=\"none\" />",
  "coins": "<circle cx=\"9\" cy=\"9\" r=\"5.5\" /><circle cx=\"15.5\" cy=\"15.5\" r=\"5\" />",
  "settings": "<path d=\"M12 5 L13.74 2.86 L17.23 4.31 L16.95 7.05 L16.95 7.05 L19.69 6.77 L21.14 10.26 L19 12 L19 12 L21.14 13.74 L19.69 17.23 L16.95 16.95 L16.95 16.95 L17.23 19.69 L13.74 21.14 L12 19 L12 19 L10.26 21.14 L6.77 19.69 L7.05 16.95 L7.05 16.95 L4.31 17.23 L2.86 13.74 L5 12 L5 12 L2.86 10.26 L4.31 6.77 L7.05 7.05 L7.05 7.05 L6.77 4.31 L10.26 2.86 L12 5 Z\" /><circle cx=\"12\" cy=\"12\" r=\"2.8\" />",
  "user": "<circle cx=\"12\" cy=\"8.5\" r=\"4\" /><path d=\"M4.5 20.5a7.5 7.5 0 0 1 15 0\" />",
  "status-online": "<circle cx=\"12\" cy=\"12\" r=\"7\" /><circle cx=\"12\" cy=\"12\" r=\"3.2\" fill=\"currentColor\" stroke=\"none\" />",
  "status-idle": "<circle cx=\"12\" cy=\"12\" r=\"7\" /><circle cx=\"12\" cy=\"12\" r=\"2.5\" />",
  "extension": "<rect x=\"4\" y=\"9\" width=\"16\" height=\"11\" rx=\"2.5\" /><rect x=\"7\" y=\"5\" width=\"3\" height=\"4\" rx=\"1\" /><rect x=\"14\" y=\"5\" width=\"3\" height=\"4\" rx=\"1\" />",
  "webhook": "<circle cx=\"12\" cy=\"6\" r=\"2.5\" /><circle cx=\"6.5\" cy=\"16.5\" r=\"2.5\" /><circle cx=\"17.5\" cy=\"16.5\" r=\"2.5\" /><line x1=\"10.8\" y1=\"8.2\" x2=\"7.7\" y2=\"14.3\" /><line x1=\"13.2\" y1=\"8.2\" x2=\"16.3\" y2=\"14.3\" /><line x1=\"9\" y1=\"16.5\" x2=\"15\" y2=\"16.5\" />",
  "shield-alert": "<path d=\"M12 3.5 19 6.5v5.2c0 4.2-2.8 7.3-7 8.8-4.2-1.5-7-4.6-7-8.8V6.5z\" /><line x1=\"12\" y1=\"8.5\" x2=\"12\" y2=\"13\" /><circle cx=\"12\" cy=\"16\" r=\"0.95\" fill=\"currentColor\" stroke=\"none\" />",
  "send": "<path d=\"M21 3 10.5 13.5\" /><path d=\"M21 3l-6.5 18-4-7.5L3 9.5z\" />",
  "arrow-up": "<line x1=\"12\" y1=\"20\" x2=\"12\" y2=\"5\" /><path d=\"M6 11l6-6 6 6\" />",
  "stop": "<rect x=\"6.5\" y=\"6.5\" width=\"11\" height=\"11\" rx=\"2\" />",
} as const;

export type IconName = keyof typeof ICON_BODIES;
