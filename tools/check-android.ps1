$ErrorActionPreference='Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$env:JAVA_HOME='D:\Android\Android Studio\jbr'
& 'D:\Android\Android Studio\jbr\bin\java.exe' -cp 'D:\Android\Android Studio\plugins\Kotlin\kotlinc\lib\*' org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -kotlin-home 'D:\Android\Android Studio\plugins\Kotlin\kotlinc' -classpath 'D:\Android\Sdk\platforms\android-35\android.jar' 'src/uni_modules/anchor-audio/utssdk/app-android/AnchorService.kt' -d '.local/anchor-audio.jar'
exit $LASTEXITCODE

