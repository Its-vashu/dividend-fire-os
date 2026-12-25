import java.io.File
import java.util.Properties

plugins {
    id("com.android.application")
    id("kotlin-android")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// ---------------------------------------------------------------------------
// Release signing.
//
// The keystore and its passwords live ONLY on this machine, in android/key.properties,
// which is gitignored (here and at the repo root) along with *.jks / *.keystore. Nothing
// about the signing identity is committed, printed into a tracked file, or uploaded.
//
// If that file is missing we do NOT fall back to the debug keystore. Falling back is the
// exact bug this replaces: it produced an APK that LOOKED like a release but was signed
// with the world-readable debug key that ships with every Android SDK, so anyone could
// forge an update to an app carrying real holdings. A missing key.properties now
// fails the release build with instructions instead.
// ---------------------------------------------------------------------------
val keystorePropertiesFile = rootProject.file("key.properties")
val keystoreProperties = Properties().apply {
    if (keystorePropertiesFile.exists()) {
        keystorePropertiesFile.inputStream().use { load(it) }
    }
}

/** Read a required key, or fail with a message that says exactly what to fix. */
fun requiredKeystoreProperty(name: String): String {
    val value = keystoreProperties.getProperty(name)?.trim()
    if (value.isNullOrEmpty()) {
        throw GradleException(
            "Release signing is not configured: '$name' is missing from " +
                "${keystorePropertiesFile.path}.\n" +
                "Create a keystore once with keytool and list storeFile, storePassword, " +
                "keyAlias and keyPassword in key.properties.\n" +
                "This build will NOT fall back to debug signing."
        )
    }
    return value
}

/**
 * Resolve storeFile predictably. Gradle's bare `file()` inside an app-module script
 * resolves against android/app/, which is NOT where key.properties lives — a relative
 * path there fails with a confusing "keystore not found". An absolute path is used as
 * given (the recommended setup: keep the keystore OUTSIDE the repo entirely); a relative
 * one resolves against android/, i.e. next to key.properties itself.
 */
fun resolveKeystoreFile(): File {
    val raw = requiredKeystoreProperty("storeFile")
    val f = File(raw)
    val resolved = if (f.isAbsolute) f else rootProject.file(raw)
    if (!resolved.exists()) {
        throw GradleException(
            "Keystore not found at ${resolved.absolutePath}\n" +
                "(storeFile=$raw in ${keystorePropertiesFile.path})\n" +
                "Use the full path to your .jks file."
        )
    }
    return resolved
}

android {
    namespace = "com.wealthos.wealth_os"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = JavaVersion.VERSION_17.toString()
    }

    defaultConfig {
        applicationId = "com.wealthos.wealth_os"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        // Registered only when key.properties exists, so `flutter build apk --debug`
        // and `flutter test` keep working on a checkout that has no keystore at all.
        if (keystorePropertiesFile.exists()) {
            create("release") {
                storeFile = resolveKeystoreFile()
                storePassword = requiredKeystoreProperty("storePassword")
                keyAlias = requiredKeystoreProperty("keyAlias")
                keyPassword = requiredKeystoreProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            signingConfig = if (keystorePropertiesFile.exists()) {
                signingConfigs.getByName("release")
            } else {
                // Deliberately unsigned rather than debug-signed. Packaging an unsigned
                // release APK fails loudly; a debug-signed one installs and looks fine,
                // which is how the old config hid this problem.
                null
            }

            // The app reads one bundled JSON asset and makes no network calls, so there is
            // nothing to obfuscate or strip that is worth the extra build cost and the risk
            // of a minifier breaking Flutter reflection. Kept explicit so it is a decision,
            // not a default nobody looked at.
            isMinifyEnabled = false
            isShrinkResources = false
        }
    }
}

// Fail at configuration time, with the same message, when a release build is actually
// requested without a keystore — rather than letting it run for minutes and then die
// inside the packaging task with "SigningConfig not found".
gradle.taskGraph.whenReady {
    val wantsRelease = allTasks.any { it.name.contains("Release", ignoreCase = false) }
    if (wantsRelease && !keystorePropertiesFile.exists()) {
        throw GradleException(
            "Release build requested but ${keystorePropertiesFile.path} does not exist.\n" +
                "Create the keystore and key.properties first.\n" +
                "Refusing to sign a release with debug keys."
        )
    }
}

flutter {
    source = "../.."
}
