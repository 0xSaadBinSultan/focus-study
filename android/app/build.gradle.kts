import java.io.File

plugins { id("com.android.application"); id("org.jetbrains.kotlin.android") }
android {
    namespace = "dev.saad.focusstudy"
    compileSdk = 35
    defaultConfig { applicationId = "dev.saad.focusstudy"; minSdk = 26; targetSdk = 35; versionCode = 1; versionName = "1.0.0" }
    val keyDirectory = File(System.getProperty("user.home"), ".local/state/focus-study/signing")
    signingConfigs {
        create("localRelease") {
            val key = File(keyDirectory, "release.p12")
            val password = File(keyDirectory, "key.pass")
            if (key.exists() && password.exists()) {
                storeFile = key; storePassword = password.readText().trim(); keyAlias = "focus-study"; keyPassword = password.readText().trim()
            }
        }
    }
    buildTypes { release { if (File(keyDirectory, "release.p12").exists()) signingConfig = signingConfigs.getByName("localRelease"); isMinifyEnabled = true; isShrinkResources = true; proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro") } }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
    lint { abortOnError = true }
}
dependencies { testImplementation("junit:junit:4.13.2"); testImplementation("org.json:json:20240303") }
