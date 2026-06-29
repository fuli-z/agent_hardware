## 关于未完成工作的细节

### 1. 关于器件respeaker声卡器件的调参

我的代码中并没有实现AEC功能，该功能是通过声卡自带的算法实现的。但是按照官方推荐的方式写了对应的代码后，AEC并没有正确运行。在查阅了官方文档之后发现是没有做好器件的调参，故需要针对该器件做好调参。

可参考的官方文档为：

1. 器件介绍：https://wiki.seeedstudio.com/cn/respeaker_flex_introduction/

2. 调参手册：https://www.xmos.com/documentation/XM-014888-PC/html/modules/fwk_xvf/doc/user_guide/04_tuning_the_application.html#tuning-the-project-parameters

3. 他人可考察的调参经验：https://blog.csdn.net/Nautiluss/article/details/156274694?spm=1001.2014.3001.5502

### 2. 关于clieng.py中的核心类的Client的关闭方法的实现

我没有做好Client类的关闭方法，有时候会造成资源浪费，当然强行使用Ctrl+C也行，只是这样不太好。