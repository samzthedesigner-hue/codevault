plugins { id("com.android.application"); id("org.jetbrains.kotlin.android") }

val buildNumber = System.getenv("GITHUB_RUN_NUMBER")?.toIntOrNull() ?: 1
android {
 namespace = "com.codevault.app"
 compileSdk = 35
 defaultConfig {
  applicationId = "com.codevault.app"
  minSdk = 26
  targetSdk = 35
  versionCode = buildNumber
  versionName = "1.0.$buildNumber"
  buildConfigField("String", "API_BASE_URL", "\"https://codevault-edge.samzthedesigner.workers.dev\"")
 }
 signingConfigs {
  create("release") {
   val storeFilePath = System.getenv("CV_KEYSTORE_FILE")
   if (storeFilePath != null) {
    storeFile = file(storeFilePath)
    storePassword = System.getenv("CV_KEYSTORE_PASSWORD")
    keyAlias = System.getenv("CV_KEY_ALIAS")
    keyPassword = System.getenv("CV_KEY_PASSWORD")
   }
  }
 }
 buildTypes {
  getByName("release") {
   isMinifyEnabled = false
   signingConfig = signingConfigs.getByName("release")
  }
 }
 buildFeatures { buildConfig = true }
 compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
 kotlinOptions { jvmTarget = "17" }
}

dependencies {
 implementation("androidx.fragment:fragment-ktx:1.8.5")
 implementation("androidx.work:work-runtime-ktx:2.10.0")
}
