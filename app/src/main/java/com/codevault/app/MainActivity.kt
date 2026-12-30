package com.codevault.app

import androidx.fragment.app.FragmentActivity
import android.os.Bundle
import android.graphics.Color
import android.graphics.Typeface
import android.view.Gravity
import android.view.View
import android.content.Context
import android.text.InputType
import android.widget.*
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors
import android.util.Base64
import android.content.Intent
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricPrompt
import androidx.core.content.ContextCompat
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import java.security.KeyStore

class MainActivity : FragmentActivity() {
 private val navy=Color.rgb(7,21,47)
 private val panel=Color.rgb(13,32,65)
 private val blue=Color.rgb(87,153,255)
 private val white=Color.WHITE
 private val muted=Color.rgb(173,190,218)
 private val executor=Executors.newSingleThreadExecutor()
 private lateinit var vault:VaultDatabase
 private var auth=""
 private var serverConnected=false
 private var editingId:String?=null
 private lateinit var root:LinearLayout
 private lateinit var list:LinearLayout
 private lateinit var titleInput:EditText
 private lateinit var codeInput:EditText
 private lateinit var languageInput:EditText
 private lateinit var tagsInput:EditText
 private lateinit var searchInput:EditText
 private lateinit var status:TextView
 private val exportRequest=4101
 private val importRequest=4102
 private val archiveRequest=4103
 private val selectedRepositories=linkedMapOf<String,JSONObject>()
 private var pendingArchiveJobId:String?=null
 private var screenState="login"
 private var refreshAction:(()->Unit)?=null
 private var gestureStartX=0f
 private var gestureStartY=0f

 override fun onCreate(savedInstanceState:Bundle?){super.onCreate(savedInstanceState);vault=VaultDatabase(this);window.statusBarColor=navy;window.navigationBarColor=navy;showLogin()}
 private fun warmRenderInBackground(){
  // Wake the PDF/export service through Cloudflare without delaying the UI.
  executor.execute{
   try{
    val connection=(URL(BuildConfig.API_BASE_URL.trimEnd('/')+"/api/pdf/health").openConnection() as HttpURLConnection)
    connection.connectTimeout=5000;connection.readTimeout=7000;connection.requestMethod="GET"
    connection.inputStream.use{it.readBytes()}
    connection.disconnect()
   }catch(_:Exception){ /* Render may be asleep; the app remains fully usable. */ }
  }
 }

 private fun layout():LinearLayout{
  val scroll=ScrollView(this).apply{setBackgroundColor(navy)}
  root=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL;setPadding(dp(20),dp(24),dp(20),dp(28));setBackgroundColor(navy)}
  scroll.addView(root);setContentView(scroll);return root
 }
 private fun connectToCloudflare(){
  request("GET","/health"){data,err->
   serverConnected=err==null&&data?.optString("edge")=="cloudflare"
   if(serverConnected){status.text="Cloudflare connected · Local SQL vault ready";syncServerDatabases()}
   else{status.text="Offline · Local SQL vault ready";if(err!=null)toast("Cloud sync unavailable; all local features remain available.")}
  }
 }
 private fun showLogin(){
  screenState="login";refreshAction=null
  layout()
  root.addView(logoView(),LinearLayout.LayoutParams(dp(76),dp(76)).apply{gravity=Gravity.CENTER;bottomMargin=dp(12)})
  root.addView(label("CODEVAULT",28f,blue,true),match())
  root.addView(label("Unlock your notebook with fingerprint",14f,muted),match())
  val stored=getSharedPreferences("codevault_biometric",Context.MODE_PRIVATE)
  if(stored.contains("ciphertext") && biometricAvailable()){
   root.addView(label("Touch the fingerprint scanner to continue",13f,muted),top(24))
   root.addView(button("🫆  SCAN FINGERPRINT"){
    unlockWithBiometric()
   },top(16))
   root.addView(button("Open local vault offline"){auth="";serverConnected=false;showNotebook()},top(10))
   root.post{unlockWithBiometric()}
  }else{
   showCredentialEnrollment()
  }
 }
 private fun biometricAvailable():Boolean =
  BiometricManager.from(this).canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG)==BiometricManager.BIOMETRIC_SUCCESS
 private fun showCredentialEnrollment(){
  layout()
  root.addView(logoView(),LinearLayout.LayoutParams(dp(76),dp(76)).apply{gravity=Gravity.CENTER;bottomMargin=dp(12)})
  root.addView(label("FINGERPRINT SETUP",20f,blue,true),match())
  root.addView(label("No account, username or password required. CodeVault creates a private device key and protects it with your phone's fingerprint authentication.",12f,muted),top(8))
  root.addView(button("🫆  SET UP FINGERPRINT ACCESS"){
   if(!biometricAvailable()){toast("Enable fingerprint authentication in Android settings first");return@button}
   val bytes=ByteArray(32);java.security.SecureRandom().nextBytes(bytes)
   val token=Base64.encodeToString(bytes,Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)
   val payload=JSONObject().put("token",token)
   request("POST","/api/device/enroll",payload){_,err->
    if(err!=null){toast("Device setup failed: $err");return@request}
    enrollBiometricCredential("Bearer "+token)
   }
  },top(22))
  root.addView(button("Open local vault offline"){auth="";serverConnected=false;showNotebook()},top(10))
 }
 private fun biometricKey():SecretKey{
  val store=KeyStore.getInstance("AndroidKeyStore").apply{load(null)}
  val existing=store.getKey("CodeVaultBiometricKey",null) as? SecretKey
  if(existing!=null)return existing
  val generator=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore")
  generator.init(KeyGenParameterSpec.Builder("CodeVaultBiometricKey",KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
   .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
   .setUserAuthenticationRequired(true).setInvalidatedByBiometricEnrollment(false).build())
  return generator.generateKey()
 }
 private fun biometricPrompt(cipher:Cipher,success:(Cipher)->Unit){
  val prompt=BiometricPrompt(this,ContextCompat.getMainExecutor(this),object:BiometricPrompt.AuthenticationCallback(){
   override fun onAuthenticationSucceeded(result:BiometricPrompt.AuthenticationResult){
    result.cryptoObject?.cipher?.let{success(it)} ?: toast("Fingerprint verification did not return a secure key")
   }
   override fun onAuthenticationError(code:Int,message:CharSequence){toast(message.toString())}
  })
  val info=BiometricPrompt.PromptInfo.Builder().setTitle("Unlock CodeVault")
   .setSubtitle("Verify your fingerprint to continue")
   .setNegativeButtonText("Cancel")
   .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG).build()
  prompt.authenticate(info,BiometricPrompt.CryptoObject(cipher))
 }
 private fun enrollBiometricCredential(value:String){
  try{
   val cipher=Cipher.getInstance("AES/GCM/NoPadding");cipher.init(Cipher.ENCRYPT_MODE,biometricKey())
   biometricPrompt(cipher){authenticated->
    val encrypted=authenticated.doFinal(value.toByteArray(Charsets.UTF_8))
    getSharedPreferences("codevault_biometric",Context.MODE_PRIVATE).edit()
     .putString("iv",Base64.encodeToString(authenticated.iv,Base64.NO_WRAP))
     .putString("ciphertext",Base64.encodeToString(encrypted,Base64.NO_WRAP)).apply()
    auth=value;serverConnected=false;showNotebook();warmRenderInBackground();connectToCloudflare();runLoginSyncProbe();toast("Fingerprint unlock enabled")
   }
  }catch(e:Exception){showCredentialEnrollment();toast("Could not enable fingerprint unlock: ${e.message}")}
 }
 private fun unlockWithBiometric(){
  try{
   val prefs=getSharedPreferences("codevault_biometric",Context.MODE_PRIVATE)
   val iv=Base64.decode(prefs.getString("iv",""),Base64.NO_WRAP)
   val encrypted=Base64.decode(prefs.getString("ciphertext",""),Base64.NO_WRAP)
   val cipher=Cipher.getInstance("AES/GCM/NoPadding")
   cipher.init(Cipher.DECRYPT_MODE,biometricKey(),GCMParameterSpec(128,iv))
   biometricPrompt(cipher){authenticated->
    val credential=String(authenticated.doFinal(encrypted),Charsets.UTF_8)
    if(credential.startsWith("Basic ")){
     prefs.edit().clear().apply()
     auth="";serverConnected=false
     showCredentialEnrollment()
     toast("Security update: set up fingerprint access again. No account details are needed.")
     return@biometricPrompt
    }
    auth=credential
    request("GET","/api/catalog"){_,err->
     if(err==null){serverConnected=true;showNotebook();warmRenderInBackground();runLoginSyncProbe();connectToCloudflare()}
     else{auth="";serverConnected=false;toast("Sign-in could not reach CodeVault: $err. Retry fingerprint unlock when online.");showLogin()}
    }
   }
  }catch(e:Exception){toast("Fingerprint unlock needs setup again: ${e.message}");showCredentialEnrollment()}
 }
 private fun runLoginSyncProbe(){
  request("GET","/api/diagnostics/database"){_,err->
   if(err==null)toast("Neon and Cloudflare D1 automatic write/read checks passed")
   else toast("Server database verification will retry: "+err)
  }
  val prefs=getSharedPreferences("codevault_sync_probe",Context.MODE_PRIVATE)
  if(prefs.getBoolean("completed",false))return
  val marker="CodeVault login sync verification · "+java.util.UUID.randomUUID().toString()
  val code="CodeVault automatic synchronization check. This small record verifies Android SQLite → Neon PostgreSQL → Cloudflare D1. Probe: "+marker
  val localId=vault.saveSnippet(null,"CodeVault Sync Check","Text",JSONArray().put("system-probe"),code)
  val body=JSONObject().put("title","CodeVault Sync Check").put("language","Text")
   .put("tags",JSONArray().put("system-probe")).put("code",code)
  request("POST","/api/snippets",body){saved,err->
   if(err==null){
    val serverId=saved?.optString("id").orEmpty()
    if(serverId.isNotBlank())vault.setServerId(localId,serverId)
    prefs.edit().putBoolean("completed",true).apply()
    toast("Automatic sync check saved to Android SQL, Neon and queued for Cloudflare D1")
   }else{
    toast("Local sync check saved; server sync will retry after reconnecting: $err")
   }
  }
 }
 private fun showNotebook(){
  screenState="notebook";refreshAction={syncServerDatabases()}
  layout()
  root.addView(logoView(),LinearLayout.LayoutParams(dp(64),dp(64)).apply{gravity=Gravity.CENTER;bottomMargin=dp(8)})
  root.addView(label("CODEVAULT",26f,white,true),match())
  root.addView(label("YOUR PERSONAL CODE NOTEBOOK",11f,blue,true),top(4))
  status=label(if(serverConnected)"Server connected · Local SQL vault ready" else "Offline · Local SQL vault ready",12f,muted);root.addView(status,top(12))
  root.addView(label("Code Notebook",18f,white,true),top(24))
  val toolbar=LinearLayout(this).apply{orientation=LinearLayout.HORIZONTAL}
  toolbar.addView(button("+ NEW"){clearEditor();titleInput.requestFocus()},LinearLayout.LayoutParams(0,dp(54),1f))
  toolbar.addView(button("Export"){exportSnippets()},LinearLayout.LayoutParams(0,dp(54),1f))
  toolbar.addView(button("Import"){importSnippets()},LinearLayout.LayoutParams(0,dp(54),1f))
  root.addView(toolbar,top(10))
  root.addView(button("Lock CodeVault"){auth="";serverConnected=false;showLogin()},top(8))
  root.addView(button("Clear all snippets"){confirmClearAll()},top(8))
  root.addView(label("Add or edit snippet",13f,muted,true),top(16))
  titleInput=input("Snippet name");languageInput=input("Language (Kotlin, Python, SQL…)");tagsInput=input("Tags, separated by commas")
  codeInput=input("Paste your code here").apply{minLines=7;gravity=Gravity.TOP or Gravity.START;inputType=InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS}
  root.addView(titleInput,top(10));root.addView(languageInput,top(8));root.addView(tagsInput,top(8));root.addView(codeInput,top(8))
  root.addView(button("Save snippet"){saveSnippet()},top(10))
  root.addView(button("Clear editor"){clearEditor()},top(8))
  root.addView(button("Search public code sources"){showSearch()},top(8))
  root.addView(button("Sync the two server databases"){syncServerDatabases()},top(8))
  root.addView(button("Inspect mirrored database records"){showMirror()},top(8))
  root.addView(button("PDF export history"){showExportHistory()},top(8))
  root.addView(label("Your saved snippets",19f,white,true),top(28))
  searchInput=input("Search by name, language or tags");root.addView(searchInput,top(10))
  list=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL};root.addView(list,top(12))
  searchInput.addTextChangedListener(object:android.text.TextWatcher{
   override fun beforeTextChanged(s:CharSequence?,start:Int,count:Int,after:Int){}
   override fun onTextChanged(s:CharSequence?,start:Int,before:Int,count:Int){loadSnippets(searchInput.text.toString())}
   override fun afterTextChanged(s:android.text.Editable?){}
  })
  root.addView(button("Refresh cloud data"){syncServerDatabases()},top(22));loadSnippets()
 }
 private fun saveSnippet(){
  val title=titleInput.text.toString().trim();val code=codeInput.text.toString()
  if(title.isBlank()||code.isBlank()){toast("A name and code are required");return}
  val tags=JSONArray();tagsInput.text.toString().split(",").map{it.trim()}.filter{it.isNotEmpty()}.forEach{tags.put(it)}
  val id=vault.saveSnippet(editingId?.toLongOrNull(),title,languageInput.text.toString().trim().ifBlank{"Other"},tags,code)
  toast(if(editingId==null)"Saved to this device's SQL database" else "Updated in this device's SQL database")
  run {
   val payload=JSONObject().put("title",title).put("language",languageInput.text.toString().trim().ifBlank{"Other"}).put("tags",tags).put("code",code)
   val remoteId=if(editingId!=null)vault.serverId(id) else null
   val method=if(remoteId.isNullOrBlank())"POST" else "PUT"
   val path=if(remoteId.isNullOrBlank())"/api/snippets" else "/api/snippets/"+remoteId
   request(method,path,payload){data,err->
    if(err!=null)toast("Saved locally; server sync pending: "+err)
    else {val rid=data?.optString("id").orEmpty();if(rid.isNotBlank())vault.setServerId(id,rid);toast("Saved to Android SQL, Neon and queued for Cloudflare D1")}
   }
  }
  clearEditor();loadSnippets()
 }
 private fun loadSnippets(query:String=""){
  list.removeAllViews()
  val snippets=vault.snippets(query)
  if(snippets.isEmpty()){list.addView(label("No local snippets yet. Paste code above and save it.",14f,muted));return}
  for(item in snippets)list.addView(snippetCard(item),top(10))
  status.text="${snippets.size} local snippets · ${vault.mirrorCount()} mirrored records"
 }
 private fun syncServerDatabases(offset:Int=0,totalSaved:Int=0,syncStartedAt:Long=System.currentTimeMillis()){
  status.text="Syncing Neon PostgreSQL and Cloudflare D1 records · page "+(offset/50+1)+"…"
  request("GET","/api/catalog?offset="+offset+"&limit=50"){data,err->
   if(err!=null){status.text="Sync failed";toast("Server mirror sync failed: $err");return@request}
   Thread {
    try{
     vault.purgeDiagnosticMirrorItems()
     var saved=0
     fun mirrorRows(rows:JSONArray?,source:String,kind:String,titleOf:(JSONObject)->String,subtitleOf:(JSONObject)->String,contentOf:(JSONObject)->String){
      if(rows==null)return
      for(i in 0 until rows.length()){
       val p=rows.optJSONObject(i)?:continue
       val tags=p.optJSONArray("tags")?.toString().orEmpty()
       if(p.optString("title").startsWith("[CodeVault Sync Probe]")||tags.contains("system-probe")||p.optString("entity_id").contains("system-probe"))continue
       val recordId=p.optString("id").ifBlank{p.optString("event_id").ifBlank{p.optString("key").ifBlank{i.toString()}}}
       val title=titleOf(p).ifBlank{"$kind $recordId"}
       val subtitle=subtitleOf(p)
       val content=contentOf(p).ifBlank{p.toString(2)}
       vault.upsertMirror("$source-$kind-$recordId",source,kind,title,subtitle,content,p)
       saved++
      }
     }
     val neon=data?.optJSONObject("neon")?:JSONObject()
     mirrorRows(neon.optJSONArray("repositories"),"Neon PostgreSQL","repository",
      {it.optString("full_name",it.optString("name"))},
      {it.optString("platform")+" · "+it.optString("primary_language")+" · "+it.optString("stars")+" stars"},
      {it.optString("description").ifBlank{it.toString(2)}})
     mirrorRows(neon.optJSONArray("source_files"),"Neon PostgreSQL","source_file",
      {it.optString("filename",it.optString("path"))},
      {it.optString("repository_name")+" · "+it.optString("language")+" · "+it.optString("record_kind")},
      {it.optString("content_text").ifBlank{it.optString("content_preview")}})
     mirrorRows(neon.optJSONArray("collections"),"Neon PostgreSQL","collection",
      {it.optString("name")},{it.optString("status")},{it.toString(2)})
     mirrorRows(neon.optJSONArray("collection_items"),"Neon PostgreSQL","collection_item",
      {it.optString("repository_name")+"/"+it.optString("path")},
      {it.optString("platform")+" · "+it.optString("language")},{it.toString(2)})
     mirrorRows(neon.optJSONArray("export_jobs"),"Neon PostgreSQL","export_job",
      {it.optString("id")},{it.optString("status")+" · "+it.optInt("total_entries")+" files · "+it.optInt("total_pdfs")+" PDFs"},{it.toString(2)})
     mirrorRows(neon.optJSONArray("export_files"),"Neon PostgreSQL","export_file",
      {it.optString("file_name")},{it.optString("job_id")+" · "+it.optLong("file_size")+" bytes"},{it.toString(2)})
     mirrorRows(neon.optJSONArray("app_meta"),"Neon PostgreSQL","app_meta",
      {it.optString("key")},{it.optString("updated_at")},{it.optString("value").ifBlank{it.toString(2)}})
     mirrorRows(neon.optJSONArray("code_snippets"),"Neon PostgreSQL","code_snippet",
      {it.optString("title")},{it.optString("language")},{it.optString("code").ifBlank{it.toString(2)}})
     mirrorRows(neon.optJSONArray("sync_outbox"),"Neon PostgreSQL","sync_outbox",
      {it.optString("entity_type")+" · "+it.optString("entity_id")},
      {it.optString("operation")+" · "+it.optString("created_at")},
      {it.optString("payload_preview").ifBlank{it.toString(2)}})
     val edge=data?.optJSONObject("cloudflare_d1")?:JSONObject()
     mirrorRows(edge.optJSONArray("repositories"),"Cloudflare D1","repository_projection",
      {it.optString("full_name",it.optString("name"))},
      {it.optString("platform")+" · "+it.optString("primary_language")+" · "+it.optString("stars")+" stars"},
      {it.optString("description").ifBlank{it.toString(2)}})
     mirrorRows(edge.optJSONArray("sync_events"),"Cloudflare D1","sync_event",
      {it.optString("entity_type")+" · "+it.optString("entity_id")},
      {it.optString("operation")+" · "+it.optString("created_at")},
      {it.optString("payload_preview").ifBlank{it.toString(2)}})
     mirrorRows(edge.optJSONArray("code_snippets"),"Cloudflare D1","code_snippet",
      {it.optString("title")},{it.optString("language")},{it.optString("code").ifBlank{it.toString(2)}})
     runOnUiThread{
      val edgeReady=edge.optBoolean("available",false)
      val cumulative=totalSaved+saved
      val pageInfo=data?.optJSONObject("pagination")
      val more=pageInfo?.optBoolean("has_more",false)?:false
      if(more){
       status.text="$cumulative records mirrored · Loading next server database page…"
       syncServerDatabases(offset+50,cumulative,syncStartedAt)
      }else if(pageInfo!=null){
       vault.pruneMirrorItemsBefore(syncStartedAt)
       status.text="$cumulative records mirrored · Neon connected · Cloudflare D1 "+if(edgeReady)"connected" else "not connected"
       toast(if(edgeReady)"All paginated Neon and Cloudflare D1 records mirrored locally" else "Neon mirrored; Cloudflare D1 is not connected yet")
      }else{
       status.text="$cumulative records mirrored · Server pagination update required"
       toast("Only the first server page was returned; existing local mirror records were preserved.")
      }
     }
    }catch(e:Exception){runOnUiThread{status.text="Mirror sync failed";toast("Mirror data error: ${e.message}")}}
   }.start()
  }
 }
 private fun showSearch(){
  screenState="search";refreshAction=null
  layout()
  root.addView(label("PUBLIC CODE SEARCH",22f,white,true),match())
  root.addView(label("Find repositories by name or programming language, then open and read their actual source files directly inside CodeVault. No website hand-off, project-description cards, or copy-link actions.",12f,muted),top(6))
  val query=input("Search source-code repositories or programming languages")
  val language=input("Language filter (optional, e.g. Python)")
  root.addView(query,top(14));root.addView(language,top(8))
  val platforms=listOf("github","gitlab","codeberg","software_heritage","huggingface")
  val selected=mutableSetOf<String>().apply{addAll(platforms)}
  val toggles=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL}
  platforms.forEach{platform->
   val cb=CheckBox(this).apply{text=platform.replace("_"," ");isChecked=true;setTextColor(white);buttonTintList=android.content.res.ColorStateList.valueOf(blue);setOnCheckedChangeListener{_,checked->if(checked)selected.add(platform) else selected.remove(platform)}}
   toggles.addView(cb)
  }
  root.addView(label("Search sources",13f,muted,true),top(12));root.addView(toggles,top(4))
  val results=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL}
  root.addView(results,top(12))
  var currentPage=1
  var lastQuery=""
  var lastLanguage="All"
  var lastPlatforms=emptyList<String>()
  lateinit var loadPage:(Boolean)->Unit
  val loadMore=button("Load more results"){
   currentPage++
   loadPage(false)
  }
  loadMore.isEnabled=false
  loadPage = { reset:Boolean ->
   if(reset){
    currentPage=1
    lastQuery=query.text.toString().trim()
    lastLanguage=language.text.toString().trim().ifBlank{"All"}
    lastPlatforms=selected.toList()
    results.removeAllViews()
   }
   loadMore.isEnabled=false
   if(loadMore.parent!=null)(loadMore.parent as android.view.ViewGroup).removeView(loadMore)
   results.addView(label(if(currentPage==1)"Searching selected sources…" else "Loading page $currentPage…",13f,muted))
   val body=JSONObject().put("query",lastQuery).put("language",lastLanguage)
    .put("limit",20).put("page",currentPage).put("platforms",JSONArray(lastPlatforms))
   request("POST","/api/search",body){data,err->
    if(results.childCount>0)results.removeViewAt(results.childCount-1)
    if(err!=null){
     results.addView(label("Search failed: "+err,13f,muted))
     loadMore.isEnabled=currentPage>1
     if(loadMore.isEnabled)results.addView(loadMore,top(12))
     return@request
    }
    val rows=data?.optJSONArray("results")?:JSONArray()
    val heading=if(currentPage==1)"${data?.optInt("count",rows.length())?:rows.length()} results on page 1" else "Page $currentPage · ${rows.length()} more results"
    results.addView(label(heading,12f,blue,true),top(8))
    for(i in 0 until rows.length()) addSearchResultCard(results,rows.getJSONObject(i))
    if(rows.length()==0){
     results.addView(label(if(currentPage==1)"No matching projects found." else "You've reached the end of the available results.",13f,muted),top(8))
     loadMore.isEnabled=false
    }else{
     loadMore.isEnabled=true
     if(loadMore.parent==null)results.addView(loadMore,top(12))
    }
   }
  }
  refreshAction={loadPage(true)}
  root.addView(button("Search all selected sources"){
   val q=query.text.toString().trim()
   if(q.length<2 && language.text.toString().trim().length<2){toast("Enter a project name or a programming language");return@button}
   if(selected.isEmpty()){toast("Select at least one source");return@button}
   loadPage(true)
  },top(14))
  root.addView(button("Create PDF archive from selected repositories"){createPdfArchive()},top(10))
  root.addView(button("Back to notebook"){showNotebook()},top(10))
 }
 private fun addSearchResultCard(results:LinearLayout,item:JSONObject){
  val card=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL;setPadding(dp(12),dp(12),dp(12),dp(12));setBackgroundColor(panel)}
  val name=item.optString("full_name",item.optString("name"))
  card.addView(label(name,15f,blue,true),match())
  card.addView(label(item.optString("platform")+" · "+item.optString("kind")+" · "+item.optString("language"),11f,muted),top(4))
  card.addView(label("Repository match · source files are opened inside CodeVault",11f,muted),top(6))
  card.addView(button("VIEW SOURCE CODE"){browseRepositoryFiles(item)},top(10))
  val selectionKey=item.optString("platform")+":"+item.optString("full_name")
  card.addView(CheckBox(this).apply{text="Include source files in PDF archive";setTextColor(muted);buttonTintList=android.content.res.ColorStateList.valueOf(blue);isChecked=selectedRepositories.containsKey(selectionKey);setOnCheckedChangeListener{_,checked->if(checked){if(selectedRepositories.size>=50){isChecked=false;toast("PDF export accepts up to 50 repositories per archive. Remove one selection first.");}else selectedRepositories[selectionKey]=JSONObject(item.toString())}else selectedRepositories.remove(selectionKey)}},top(6))
  results.addView(card,top(10))
 }
 private fun createPdfArchive(){
  if(auth.isBlank()){toast("Unlock CodeVault before generating PDFs");return}
  if(selectedRepositories.isEmpty()){toast("Select at least one repository first");return}
  val repositories=JSONArray()
  selectedRepositories.values.forEach{repositories.put(it)}
  val payload=JSONObject().put("repositories",repositories).put("batch_size",50)
  toast("Starting PDF archive job…")
  request("POST","/api/exports",payload){data,err->
   if(err!=null){toast("Could not start PDF export: $err");return@request}
   val id=data?.optString("id").orEmpty()
   if(id.isBlank()){toast("Export service returned no job ID");return@request}
   selectedRepositories.clear()
   pollExportJob(id,0)
  }
 }
 private fun pollExportJob(jobId:String,attempt:Int){
  if(attempt>=180){toast("PDF export is taking longer than expected. Check export history later.");return}
  request("GET","/api/exports/"+jobId){data,err->
   if(err!=null){android.os.Handler(mainLooper).postDelayed({pollExportJob(jobId,attempt+1)},5000);return@request}
   when(data?.optString("status")){
    "completed"->{
     saveExportArchiveAs(jobId)
    }
    "failed"->toast("PDF export failed: "+data.optString("error","Unknown error"))
    else->android.os.Handler(mainLooper).postDelayed({pollExportJob(jobId,attempt+1)},5000)
   }
  }
 }
 private fun showExportHistory(){
  screenState="exports";refreshAction={showExportHistory()}
  layout()
  root.addView(label("PDF EXPORT HISTORY",22f,white,true),match())
  val history=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL}
  root.addView(history,top(12))
  root.addView(button("Back to notebook"){showNotebook()},top(12))
  history.addView(label("Loading export history…",13f,muted))
  request("GET","/api/exports"){data,err->
   history.removeAllViews()
   if(err!=null){history.addView(label("Could not load export history: $err",13f,muted));return@request}
   val jobs=data?.optJSONArray("jobs")?:JSONArray()
   if(jobs.length()==0){history.addView(label("No PDF exports yet. Search for repositories and select them for an archive.",13f,muted));return@request}
   for(i in 0 until jobs.length()){
    val job=jobs.getJSONObject(i);val id=job.optString("id")
    val card=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL;setPadding(dp(12),dp(12),dp(12),dp(12));setBackgroundColor(panel)}
    card.addView(label("Export "+id.take(8),15f,blue,true),match())
    card.addView(label(job.optString("status")+" · "+job.optInt("total_entries")+" source files · "+job.optInt("total_pdfs")+" PDFs",12f,muted),top(4))
    if(job.optString("status")=="completed")card.addView(button("Download ZIP"){saveExportArchiveAs(id)},top(8))
    if(job.optString("status")=="failed")card.addView(label(job.optString("error","Export failed"),12f,muted),top(5))
    history.addView(card,top(8))
   }
  }
 }
 private fun saveExportArchiveAs(jobId:String){
  pendingArchiveJobId=jobId
  val intent=Intent(Intent.ACTION_CREATE_DOCUMENT).apply{addCategory(Intent.CATEGORY_OPENABLE);type="application/zip";putExtra(Intent.EXTRA_TITLE,"CodeVault_Source_Archives.zip")}
  startActivityForResult(intent,archiveRequest)
 }
 private fun downloadExportArchive(jobId:String,destination:android.net.Uri){
  executor.execute{
   var connection:HttpURLConnection?=null
   try{
    connection=(URL(BuildConfig.API_BASE_URL.trimEnd('/')+"/api/exports/"+jobId+"/download").openConnection() as HttpURLConnection).apply{
     requestMethod="GET";connectTimeout=15000;readTimeout=120000;setRequestProperty("Authorization",auth);setRequestProperty("Accept","application/zip")
    }
    if(connection.responseCode !in 200..299)throw Exception("Download failed (HTTP "+connection.responseCode+")")
    val bytes=connection.inputStream.use{it.readBytes()}
    if(bytes.isEmpty())throw Exception("The generated archive was empty")
    contentResolver.openOutputStream(destination)?.use{it.write(bytes)}?:throw Exception("Could not write the selected file")
    runOnUiThread{toast("PDF archive saved · "+bytes.size+" bytes")}
   }catch(e:Exception){runOnUiThread{toast("PDF download failed: "+(e.message?:"network error"))}}
   finally{connection?.disconnect()}
  }
 }
 private fun browseRepositoryFiles(repo:JSONObject){
  screenState="repository_files";refreshAction={browseRepositoryFiles(repo)}
  val payload=JSONObject().put("platform",repo.optString("platform"))
   .put("full_name",repo.optString("full_name")).put("branch",repo.optString("default_branch","main"))
   .put("kind",repo.optString("kind","repository"))
   .put("origin_url",repo.optString("origin_url",repo.optString("url")))
   .put("snapshot_id",repo.optString("snapshot_id"))
  layout()
  root.addView(label(repo.optString("full_name"),20f,white,true),match())
  root.addView(label("Actual files · descriptions and promotional README text are kept separate from source code",12f,muted),top(6))
  val filters=android.widget.GridLayout(this).apply{columnCount=3;useDefaultMargins=false}
  val files=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL}
  var allRows=JSONArray()
  root.addView(filters,top(10))
  root.addView(label("Ready to copy source files",11f,muted).apply{tag="repository-copy-progress"},top(6))
  root.addView(button("COPY ALL SOURCE CODE FILES"){copyAllRepositorySource(repo,allRows)},top(8))
  root.addView(label("Copies all source-category files returned for this repository into one clipboard entry, separated by file paths.",10f,muted),top(4))
  root.addView(files,top(10))
  root.addView(button("Back to search"){showSearch()},top(12))
  var category="source"
  fun render(){
   files.removeAllViews()
   val visible=(0 until allRows.length()).map{allRows.getJSONObject(it)}.filter{category=="all"||it.optString("category","other")==category}
   val count=visible.size
   files.addView(label("$count ${if(category=="source")"source code files" else "$category files"} · content loads only when opened",12f,blue,true))
   if(count==0){files.addView(label(if(category=="source")"No source code files were found. Try Configuration, Documentation, Assets or All files." else "No files in this category.",13f,muted),top(8));return}
   visible.forEach{file->
    val card=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL;setPadding(dp(10),dp(10),dp(10),dp(10));setBackgroundColor(panel)}
    card.addView(label(file.optString("path"),13f,white,true),match())
    card.addView(label(file.optString("category").uppercase()+" · "+file.optString("language")+" · "+file.optLong("size")+" bytes",10f,muted),top(3))
    card.addView(button(if(file.optString("category")=="source")"Open source code" else "Open file"){openRepositoryFile(repo,file)},top(6))
    files.addView(card,top(8))
   }
  }
  listOf("source" to "Source","configuration" to "Config","documentation" to "Docs","assets" to "Assets","other" to "Other","all" to "All").forEach{(key,titleText)->
   val params=android.widget.GridLayout.LayoutParams(
    android.widget.GridLayout.spec(android.widget.GridLayout.UNDEFINED,1f),
    android.widget.GridLayout.spec(android.widget.GridLayout.UNDEFINED,1f)
   ).apply{width=0;height=dp(46);setMargins(dp(3),dp(3),dp(3),dp(3))}
   filters.addView(button(titleText){category=key;render()}.apply{
    textSize=10f;minWidth=0;minHeight=dp(42);setPadding(dp(1),0,dp(1),0)
   },params)
  }
  files.addView(label("Loading repository file tree…",13f,muted))
  request("POST","/api/repository/files",payload){data,err->
   files.removeAllViews()
   if(err!=null){files.addView(label("Could not list files: $err",13f,muted));return@request}
   allRows=data?.optJSONArray("files")?:JSONArray()
   render()
   if(data?.optBoolean("truncated")==true)files.addView(label("This listing is limited by the source host or Cloudflare Free request budget; additional files may not be shown.",11f,muted),top(8))
  }
 }

 private fun copyAllRepositorySource(repo:JSONObject,rows:JSONArray){
  val sourceFiles=(0 until rows.length()).map{rows.getJSONObject(it)}.filter{it.optString("category")=="source"}
  if(sourceFiles.isEmpty()){toast("This repository has no source-code files in the current listing");return}
  val output=StringBuilder()
  var index=0
  var failed=0
  var totalBytes=0
  val maxBytes=1500000
  filesProgress("Fetching 0/"+sourceFiles.size+" source files…")
  fun fetchNext(){
   if(index>=sourceFiles.size){
    if(output.isEmpty()){filesProgress("No source files could be copied.");toast("No source files were retrieved");return}
    copy(output.toString())
    filesProgress("Copied "+(sourceFiles.size-failed)+" of "+sourceFiles.size+" source files")
    toast("Copied "+(sourceFiles.size-failed)+" source files"+if(failed>0){"; "+failed+" unavailable or over clipboard limit"}else{""})
    return
   }
   val file=sourceFiles[index++]
   val payload=JSONObject().put("platform",repo.optString("platform"))
    .put("full_name",repo.optString("full_name")).put("branch",repo.optString("default_branch","main"))
     .put("kind",repo.optString("kind","repository")).put("path",file.optString("path"))
   .put("sha1",file.optString("sha1"))
    .put("origin_url",repo.optString("origin_url",repo.optString("url"))).put("snapshot_id",repo.optString("snapshot_id"))
   request("POST","/api/repository/file",payload){data,err->
    if(err!=null){failed++}
    else{
     val text=data?.optString("content").orEmpty()
     val block="\n\n// ===== "+file.optString("path")+" =====\n"+text
     val bytes=block.toByteArray(Charsets.UTF_8).size
     if(text.isNotBlank()&&totalBytes+bytes<=maxBytes){output.append(block);totalBytes+=bytes}
     else if(text.isNotBlank())failed++
    }
    filesProgress("Fetching source files: "+index+"/"+sourceFiles.size+" · "+(sourceFiles.size-failed)+" ready")
    fetchNext()
   }
  }
  fetchNext()
 }
 private fun filesProgress(message:String){
  val content=findViewById<android.view.ViewGroup>(android.R.id.content) ?: return
  fun visit(view:android.view.View):TextView?{
   if(view is TextView && view.tag=="repository-copy-progress")return view
   if(view is android.view.ViewGroup)for(i in 0 until view.childCount){val found=visit(view.getChildAt(i));if(found!=null)return found}
   return null
  }
  visit(content)?.text=message
 }
 private fun openRepositoryFile(repo:JSONObject,file:JSONObject){
  val payload=JSONObject().put("platform",repo.optString("platform"))
   .put("full_name",repo.optString("full_name")).put("branch",repo.optString("default_branch","main"))
   .put("kind",repo.optString("kind","repository")).put("path",file.optString("path"))
    .put("sha1",file.optString("sha1"))
   .put("origin_url",repo.optString("origin_url",repo.optString("url"))).put("snapshot_id",repo.optString("snapshot_id"))
  toast("Opening source file…")
  request("POST","/api/repository/file",payload){data,err->
   if(err!=null){toast("Could not open source file: $err");return@request}
   val content=data?.optString("content").orEmpty()
   val box=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL;setPadding(dp(12),dp(8),dp(12),dp(8))}
   val code=TextView(this).apply{text=content;textSize=12f;typeface=Typeface.MONOSPACE;setTextColor(Color.rgb(195,222,255));setTextIsSelectable(true);setPadding(dp(8),dp(8),dp(8),dp(8))}
   val scroller=ScrollView(this);scroller.addView(code);box.addView(scroller,LinearLayout.LayoutParams(-1,dp(430)))
   val dialog=android.app.AlertDialog.Builder(this).setTitle(file.optString("path")).setView(box)
    .setNegativeButton("Close",null).setNeutralButton("Copy",null).setPositiveButton("Save to all databases",null).create()
   dialog.setOnShowListener{
    dialog.getButton(android.app.AlertDialog.BUTTON_NEUTRAL).setOnClickListener{copy(content)}
    dialog.getButton(android.app.AlertDialog.BUTTON_POSITIVE).setOnClickListener{
     val title=(repo.optString("full_name")+"/"+file.optString("path")).take(160)
     val localId=vault.saveSnippet(null,title,file.optString("language","Other"),JSONArray(),content)
     toast("Saved locally; synchronizing server copies…")
     if(serverConnected&&auth.isNotBlank()){
      val save=JSONObject().put("title",title).put("language",file.optString("language","Other")).put("tags",JSONArray().put(repo.optString("platform"))).put("code",content)
      request("POST","/api/snippets",save){saved,saveErr->
       if(saveErr==null){val remoteId=saved?.optString("id").orEmpty();if(remoteId.isNotBlank())vault.setServerId(localId,remoteId);toast("Saved to Android SQLite, Neon and queued for Cloudflare D1")}
       else toast("Saved on this device; server retry needed: $saveErr")
      }
     }else toast("Saved locally. Connect to CodeVault to sync to Neon and D1.")
     dialog.dismiss()
    }
   }
   dialog.show()
  }
 }
 private fun showMirror(){
  layout()
  root.addView(label("SERVER DATABASE MIRROR",22f,white,true),match())
  root.addView(label("Local SQL mirror of Neon and D1 repositories, source files, collections, exports, metadata, snippets and synchronization records. Every mirrored record can be inspected, copied and saved to the notebook.",12f,muted),top(6))
  val q=input("Search mirrored records");root.addView(q,top(14))
  val mirrorList=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL};root.addView(mirrorList,top(12))
  fun render(query:String){
   mirrorList.removeAllViews()
   val items=vault.mirrorItems(query)
   if(items.isEmpty())mirrorList.addView(label("No mirrored records. Sync the server databases first.",13f,muted))
   items.forEach{item->
    val card=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL;setPadding(dp(12),dp(12),dp(12),dp(12));setBackgroundColor(panel)}
    card.addView(label(item.optString("title"),16f,blue,true),match())
    card.addView(label(item.optString("source_db")+" · "+item.optString("kind")+" · "+item.optString("subtitle"),10f,muted),top(4))
    val body=item.optString("content")
    if(body.isBlank())return@forEach
    val preview=TextView(this).apply{text=body;textSize=12f;typeface=Typeface.MONOSPACE;setTextColor(Color.rgb(195,222,255));setPadding(dp(8),dp(8),dp(8),dp(8));setBackgroundColor(Color.rgb(4,13,30));maxLines=12}
    card.addView(preview,top(8))
    val actions=LinearLayout(this).apply{orientation=LinearLayout.HORIZONTAL}
    actions.addView(button("Inspect"){
     val contentText=body
     val view=TextView(this@MainActivity).apply{text=contentText;textSize=12f;typeface=Typeface.MONOSPACE;setTextColor(white);setPadding(dp(14),dp(10),dp(14),dp(10))}
     val scroll=ScrollView(this@MainActivity).apply{addView(view)}
     android.app.AlertDialog.Builder(this@MainActivity).setTitle(item.optString("title")).setView(scroll).setPositiveButton("Close",null).show()
    },LinearLayout.LayoutParams(0,dp(44),1f))
    actions.addView(button("Copy"){if(body.isBlank())toast("This record has no source/code content") else copy(body)},LinearLayout.LayoutParams(0,dp(44),1f))
    actions.addView(button("Save"){
     if(body.isBlank()){toast("This mirrored record has no content to save");return@button}
     val title=item.optString("title").take(160).ifBlank{"Saved source code"}
     val kind=item.optString("kind");val lang=if(kind=="source_file"||kind=="code_snippet")item.optString("subtitle").substringAfterLast("·").trim().take(60).ifBlank{"Other"} else "JSON"
     if(serverConnected){
      val payload=JSONObject().put("title",title).put("language",lang).put("tags",JSONArray().put("server-mirror").put(kind)).put("code",body)
      request("POST","/api/snippets",payload){saved,err->
       val localId=vault.saveSnippet(null,title,lang,JSONArray().put("server-mirror").put(kind),body)
       if(err==null){val remoteId=saved?.optString("id").orEmpty();if(remoteId.isNotBlank())vault.setServerId(localId,remoteId);toast("Source saved to Android SQL, Neon and Cloudflare D1")}
       else toast("Source saved locally; server sync failed: $err")
      }
     }else{
      vault.saveSnippet(null,title,lang,JSONArray().put("server-mirror").put(kind),body)
      toast("Source saved to this device; connect to sync server databases")
     }
    },LinearLayout.LayoutParams(0,dp(44),1f))
    card.addView(actions,top(8));mirrorList.addView(card,top(10))
   }
  }
  q.addTextChangedListener(object:android.text.TextWatcher{
   override fun beforeTextChanged(s:CharSequence?,start:Int,count:Int,after:Int){}
   override fun onTextChanged(s:CharSequence?,start:Int,before:Int,count:Int){render(q.text.toString())}
   override fun afterTextChanged(s:android.text.Editable?){}
  })
  root.addView(button("Sync server databases"){syncServerDatabases();toast("Return here after sync completes")},top(14))
  root.addView(button("Back to notebook"){showNotebook()},top(8))
  render("")
 }
 private fun snippetCard(item:JSONObject):LinearLayout{
  val card=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL;setPadding(dp(14),dp(14),dp(14),dp(14));setBackgroundColor(panel)}
  card.addView(label(item.optString("title"),17f,blue,true),match())
  val tags=item.optJSONArray("tags")?:JSONArray()
  val tagText=(0 until tags.length()).joinToString(" · "){tags.optString(it)}
  card.addView(label(item.optString("language","Other")+(if(tagText.isNotBlank())"  ·  $tagText" else ""),11f,muted),top(4))
  val code=TextView(this).apply{text=item.optString("code");textSize=12f;typeface=Typeface.MONOSPACE;setTextColor(Color.rgb(195,222,255));setPadding(dp(10),dp(10),dp(10),dp(10));setBackgroundColor(Color.rgb(4,13,30));maxLines=8}
  card.addView(code,top(10))
  val actions=LinearLayout(this).apply{orientation=LinearLayout.HORIZONTAL}
  actions.addView(button("Inspect"){android.app.AlertDialog.Builder(this@MainActivity).setTitle(item.optString("title")).setMessage(item.optString("code")).setPositiveButton("Close",null).show()},LinearLayout.LayoutParams(0,dp(46),1f))
  actions.addView(button("Copy"){copy(item.optString("code"))},LinearLayout.LayoutParams(0,dp(46),1f))
  actions.addView(button("Edit"){
   editingId=item.optString("id");titleInput.setText(item.optString("title"));languageInput.setText(item.optString("language"));tagsInput.setText(tagText);codeInput.setText(item.optString("code"));toast("Snippet loaded into editor")
  },LinearLayout.LayoutParams(0,dp(46),1f))
  actions.addView(button("Delete"){deleteSnippet(item.optString("id"))},LinearLayout.LayoutParams(0,dp(46),1f))
  card.addView(actions,top(10));return card
 }
 private fun deleteSnippet(id:String){
  val remoteId=vault.serverId(id.toLongOrNull()?:-1L)
  vault.deleteSnippet(id)
  loadSnippets(searchInput.text.toString())
  if(serverConnected&&!remoteId.isNullOrBlank()){
   request("DELETE","/api/snippets/"+remoteId){_,err->toast(if(err==null)"Snippet deleted locally and from server databases" else "Deleted locally; server delete will need retry: $err")}
  }else toast("Snippet deleted from this device")
 }
 private fun clearEditor(){editingId=null;titleInput.setText("");languageInput.setText("");tagsInput.setText("");codeInput.setText("")}
 private fun exportSnippets(){
  val intent=Intent(Intent.ACTION_CREATE_DOCUMENT).apply{addCategory(Intent.CATEGORY_OPENABLE);type="application/json";putExtra(Intent.EXTRA_TITLE,"codevault-backup.json")}
  startActivityForResult(intent,exportRequest)
 }
 private fun importSnippets(){
  val intent=Intent(Intent.ACTION_OPEN_DOCUMENT).apply{addCategory(Intent.CATEGORY_OPENABLE);type="application/json"}
  startActivityForResult(intent,importRequest)
 }
 private fun confirmClearAll(){
  android.app.AlertDialog.Builder(this).setTitle("Clear all snippets?").setMessage("This deletes notebook snippets from this device and, when connected, from the server notebook. Mirrored repository records are not affected.").setNegativeButton("Cancel",null).setPositiveButton("Clear"){_,_->
   vault.clearSnippets();loadSnippets()
   if(serverConnected)request("DELETE","/api/snippets"){data,err->toast(if(err==null)"${data?.optInt("deleted",0)} server snippets deleted" else "Local notebook cleared; server deletion failed: $err")}
   else toast("Local notebook cleared")
  }.show()
 }
 @Deprecated("Deprecated in Android API; retained for broad device compatibility")
 override fun onActivityResult(requestCode:Int,resultCode:Int,data:Intent?){
  super.onActivityResult(requestCode,resultCode,data)
  if(resultCode!=RESULT_OK||data?.data==null)return
  try{
   if(requestCode==exportRequest){
    val json=JSONArray();vault.snippets().forEach{json.put(it)}
    contentResolver.openOutputStream(data.data!!)?.use{it.write(json.toString(2).toByteArray(Charsets.UTF_8))}
    toast("Notebook backup exported")
   }else if(requestCode==archiveRequest){
    val jobId=pendingArchiveJobId?:throw Exception("No completed export is awaiting download")
    pendingArchiveJobId=null
    downloadExportArchive(jobId,data.data!!)
   }else if(requestCode==importRequest){
    val raw=contentResolver.openInputStream(data.data!!)?.bufferedReader()?.use{it.readText()}?:throw Exception("Could not read file")
    val imported=JSONArray(raw);var count=0
    for(i in 0 until imported.length()){
     val item=imported.getJSONObject(i);val tags=item.optJSONArray("tags")?:JSONArray();val code=item.optString("code")
     if(item.optString("title").isNotBlank()&&code.isNotBlank()){vault.saveSnippet(null,item.optString("title").take(160),item.optString("language",item.optString("lang","Other")).ifBlank{"Other"},tags,code);count++}
    }
    loadSnippets();toast("$count snippets imported into local SQL")
   }
  }catch(e:Exception){toast("Notebook file error: ${e.message}")}
 }
 private fun goBack(){
  when(screenState){
   "search"->showNotebook()
   "repository_files"->showSearch()
   "notebook"->toast("You're already at the CodeVault home screen")
   else->showNotebook()
  }
 }
 override fun onBackPressed(){goBack()}
 override fun dispatchTouchEvent(ev:android.view.MotionEvent):Boolean{
  when(ev.actionMasked){
   android.view.MotionEvent.ACTION_DOWN->{gestureStartX=ev.rawX;gestureStartY=ev.rawY}
   android.view.MotionEvent.ACTION_UP->{
    val dx=ev.rawX-gestureStartX;val dy=ev.rawY-gestureStartY
    val edge=dp(28)
    if(kotlin.math.abs(dx)>dp(110)&&kotlin.math.abs(dx)>kotlin.math.abs(dy)*1.25f&&
       (gestureStartX<edge||gestureStartX>resources.displayMetrics.widthPixels-edge)){
      goBack();return true
    }
    val scroll=root.parent as? ScrollView
    if(dy>dp(130)&&dy>kotlin.math.abs(dx)*1.35f&&scroll?.scrollY==0){
      val action=refreshAction
      if(action!=null){action();return true}
    }
   }
  }
  return super.dispatchTouchEvent(ev)
 }
 private fun request(method:String,path:String,body:JSONObject?=null,done:(JSONObject?,String?)->Unit){
  executor.execute{
   var conn:HttpURLConnection?=null
   try{
    conn=(URL(BuildConfig.API_BASE_URL.trimEnd('/')+path).openConnection() as HttpURLConnection).apply{
     requestMethod=method;connectTimeout=20000;readTimeout=60000;if(auth.isNotBlank())setRequestProperty("Authorization",auth);setRequestProperty("Accept","application/json")
     if(body!=null){doOutput=true;setRequestProperty("Content-Type","application/json; charset=utf-8");outputStream.use{it.write(body.toString().toByteArray(Charsets.UTF_8))}}
    }
    val code=conn.responseCode;val stream=if(code in 200..299)conn.inputStream else conn.errorStream
    val text=stream?.bufferedReader()?.use{it.readText()}?:""
    val json=if(text.isBlank()) JSONObject() else try{JSONObject(text)}catch(_:Exception){JSONObject().put("detail",text.take(240))}
    if(code !in 200..299)throw Exception(json.optString("detail","HTTP $code — server returned an empty response"))
    if(text.isBlank())throw Exception("Server returned an empty response (HTTP $code)")
    runOnUiThread{done(json,null)}
   }catch(e:Exception){runOnUiThread{done(null,e.message?:"Network error")}}finally{conn?.disconnect()}
  }
 }
 private fun copy(value:String){
  val clipboard=getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
  clipboard.setPrimaryClip(android.content.ClipData.newPlainText("CodeVault snippet",value));toast("Code copied")
 }
 private fun logoView()=ImageView(this).apply{setImageResource(R.drawable.ic_codevault);scaleType=ImageView.ScaleType.FIT_CENTER}
 private fun input(h:String)=EditText(this).apply{hint=h;textSize=14f;setTextColor(white);setHintTextColor(muted);setPadding(dp(13),dp(8),dp(13),dp(8));setBackgroundColor(panel)}
 private fun label(value:String,size:Float,color:Int,bold:Boolean=false)=TextView(this).apply{text=value;textSize=size;setTextColor(color);if(bold)setTypeface(typeface,Typeface.BOLD)}
 private fun button(value:String,action:()->Unit)=Button(this).apply{text=value;textSize=12f;isAllCaps=false;minHeight=dp(44);setTextColor(white);backgroundTintList=android.content.res.ColorStateList.valueOf(Color.rgb(28,75,139));setOnClickListener{action()}}
 private fun match()=LinearLayout.LayoutParams(-1,-2)
 private fun top(v:Int)=LinearLayout.LayoutParams(-1,-2).apply{topMargin=dp(v)}
 private fun dp(v:Int)=(v*resources.displayMetrics.density).toInt()
 private fun toast(value:String)=Toast.makeText(this,value,Toast.LENGTH_SHORT).show()
 override fun onDestroy(){executor.shutdown();super.onDestroy()}
}
