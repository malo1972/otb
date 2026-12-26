import java.io.FileInputStream
import java.util.Properties

plugins {
    id("com.android.application")
    // Chaquopy runs the shared Python book logic (core/otb_core.py) on Android.
    id("com.chaquo.python")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

android {
    namespace = "ch.gambitgear.otb"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = "ch.gambitgear.otb"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        // Uses the version code from pubspec.yaml. When using split APKs, 1000 * ABI_VERSION
        // is added automatically by Flutter. (https://developer.android.com/studio/build/configure-apk-splits#configure-APK-versions)
        // You can force using the value of versionCode by specifying the `-P force-version-code-ignoring-abi=true`
        // flag during build.
        versionCode = flutter.versionCode
        versionName = flutter.versionName
        ndk {
            // Chaquopy needs an explicit ABI list: phones and the emulator.
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    // The upload key for Google Play lives outside the repository, in
    // ~/.otb-signing/key.properties. Without it, release builds fall back
    // to the debug key (fine for local testing, rejected by Play).
    val keyProperties = Properties().apply {
        val file = File(System.getProperty("user.home"), ".otb-signing/key.properties")
        if (file.exists()) FileInputStream(file).use { load(it) }
    }

    signingConfigs {
        if (keyProperties.isNotEmpty()) {
            create("upload") {
                storeFile = file(keyProperties.getProperty("storeFile"))
                storePassword = keyProperties.getProperty("storePassword")
                keyAlias = keyProperties.getProperty("keyAlias")
                keyPassword = keyProperties.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            // OTB_DEBUG_SIGNING=1: debug key anyway, to update a test install
            // on the phone that was signed with it
            val debugSigning = System.getenv("OTB_DEBUG_SIGNING") == "1"
            signingConfig = signingConfigs.findByName("upload")?.takeUnless { debugSigning }
                ?: signingConfigs.getByName("debug")
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

chaquopy {
    defaultConfig {
        version = "3.12"
        buildPython("/usr/bin/python3.12")
        pip {
            install("chess==1.10.0")  // newest 1.x on the Chaquopy index
            install("certifi")  // the certificates for HTTPS (Sync Books)
        }
    }
    sourceSets {
        getByName("main") {
            srcDir("../../../core")
            srcDir("../../../data")  // openings.tsv, read by otb_bridge.opening
        }
    }
}

flutter {
    source = "../.."
}

dependencies {
    // Sync Books: Google's sign-in sheet for the Drive folder (MainActivity, "otb/google")
    implementation("com.google.android.gms:play-services-auth:21.6.0")
}
