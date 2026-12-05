# sim/plates/ —— 内置底图

三张**真实拍摄**的 4:3 横幅照片，取代了原来画出来的静物球。三张都是
**SONY NEX-5N** 出的原片，题材各一，点机身角上的「底图 N/3」循环切换。

| 文件 | 题材 | 内容 | 相机 |
| --- | --- | --- | --- |
| `01-portrait.jpg` | 人物 | 持花的女性，户外自然光 | SONY NEX-5N |
| `02-landscape.jpg` | 风景 | 直射阳光下的铁路与树林 | SONY NEX-5N |
| `03-object.jpg` | 景物 | 木棚、淡蓝木门、绿色自行车 | SONY NEX-5N |

## 为什么是照片，不是画出来的

原来的 `render.live_view()` 画四个饱和小球，好处是颜色可控，坏处是**它不骗人也不真**：
球体没有肤色、没有天空渐变、没有中性灰，于是 ClassicChrome 抽色、Velvia 过饱和、
白平衡偏移这些行为在上面都看不出来。照片是唯一能验证"这档 look 到底干了什么"的底。

## 来源与许可

三张均来自 Unsplash，按 [Unsplash License](https://unsplash.com/license) 免费使用：

| 文件 | 摄影师 | 原页面 |
| --- | --- | --- |
| `01-portrait.jpg` | Alexander Shustov | https://unsplash.com/photos/AHBiSKaENwc |
| `02-landscape.jpg` | Alexander Shustov | https://unsplash.com/photos/SITaCHf7jjg |
| `03-object.jpg` | Alexander Shustov | https://unsplash.com/photos/OxzhYtL-00Y |

> 相机型号逐个取自 Unsplash 详情页的 EXIF 字段，三张都是 `SONY, NEX-5N`
> （同一个摄影师，2013 年同机拍的）。

Unsplash License 允许免费使用与修改，**不允许**把照片原样当商品出售，也不允许用来
搭一个同类图库服务。放在本仓库里当测试底图属于前者。

## 一个诚实的保留

前两张（人物、铁路）原作者加了偏暖的胶片调，不是严格意义的"直出原片"。
第三张木棚最接近中性。**如果你要拿它当调色基准，木棚那张的参考价值最高**，
人物那张的暖调会被 look 叠加，判断冷暖偏移时要以木棚为准。

要换成你自己 A7C 拍的片子，直接覆盖这三个文件即可（保持 4:3 横幅），
不用改任何代码 —— `render.PLATES` 按文件名排序读取本目录。
