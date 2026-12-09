# Keep ScreenQR Android components, models, and ZXing QR core intact under R8
-keepattributes *Annotation*,Signature,InnerClasses,EnclosingMethod
-keep class com.screenqr.** { *; }
-keep class com.google.zxing.** { *; }
-dontwarn com.google.zxing.**
-dontwarn kotlinx.coroutines.**
