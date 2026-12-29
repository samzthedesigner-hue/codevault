package com.codevault.app

import android.app.Activity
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

class MainActivity : Activity() {
 private val navy=Color.rgb(7,21,47)
 private val panel=Color.rgb(13,32,65)
 private val blue=Color.rgb(87,153,255)
 private val white=Color.WHITE
 private val muted=Color.rgb(173,190,218)
 private val executor=Executors.newSingleThreadExecutor()
 private var auth=""
 private var editingId:String?=null
 private lateinit var root:LinearLayout
 private lateinit var list:LinearLayout
 private lateinit var titleInput:EditText
 private lateinit var codeInput:EditText
 private lateinit var languageInput:EditText
 private lateinit var tagsInput:EditText
 private lateinit var searchInput:EditText
 private lateinit var status:TextView

 override fun onCreate(savedInstanceState:Bundle?){super.onCreate(savedInstanceState);window.statusBarColor=navy;window.navigationBarColor=navy;showLogin()}

 private fun layout():LinearLayout{
  val scroll=ScrollView(this).apply{setBackgroundColor(navy)}
  root=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL;setPadding(dp(20),dp(24),dp(20),dp(28));setBackgroundColor(navy)}
  scroll.addView(root);setContentView(scroll);return root
 }
 private fun showLogin(){
  layout()
  root.addView(logoView(),LinearLayout.LayoutParams(dp(76),dp(76)).apply{gravity=Gravity.CENTER;bottomMargin=dp(12)})
  root.addView(label("CODEVAULT",28f,blue,true),match())
  root.addView(label("Your personal code notebook",14f,muted),match())
  val user=input("Username")
  val pass=input("App password").apply{inputType=InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD}
  root.addView(user,top(24));root.addView(pass,top(10))
  root.addView(button("Connect to CodeVault"){
   val u=user.text.toString().trim();val p=pass.text.toString()
   if(u.isBlank()||p.isBlank()){toast("Enter your app login details");return@button}
   auth="Basic "+Base64.encodeToString("$u:$p".toByteArray(),Base64.NO_WRAP)
   request("GET","/api/snippets"){_,err->if(err==null)showNotebook() else {auth="";toast("Connection failed: $err")}}
  },top(18))
  root.addView(label("Your snippets are stored in your private database.",12f,muted),top(18))
 }
 private fun showNotebook(){
  layout()
  root.addView(logoView(),LinearLayout.LayoutParams(dp(64),dp(64)).apply{gravity=Gravity.CENTER;bottomMargin=dp(8)})\n  root.addView(label("CODEVAULT",26f,white,true),match())
  root.addView(label("YOUR PERSONAL CODE NOTEBOOK",11f,blue,true),top(4))
  status=label("Connected · Database synced",12f,muted);root.addView(status,top(12))
  root.addView(label("Save a snippet",18f,white,true),top(24))
  titleInput=input("Snippet name");languageInput=input("Language (Kotlin, Python, SQL…)");tagsInput=input("Tags, separated by commas")
  codeInput=input("Paste your code here").apply{minLines=7;gravity=Gravity.TOP or Gravity.START;inputType=InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS}
  root.addView(titleInput,top(10));root.addView(languageInput,top(8));root.addView(tagsInput,top(8));root.addView(codeInput,top(8))
  root.addView(button("Save snippet"){saveSnippet()},top(10))
  root.addView(button("Clear editor"){clearEditor()},top(8))
  root.addView(label("Your saved snippets",19f,white,true),top(28))
  searchInput=input("Search by name, language or tags");root.addView(searchInput,top(10))
  list=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL};root.addView(list,top(12))
  searchInput.addTextChangedListener(object:android.text.TextWatcher{
   override fun beforeTextChanged(s:CharSequence?,start:Int,count:Int,after:Int){}
   override fun onTextChanged(s:CharSequence?,start:Int,before:Int,count:Int){loadSnippets(searchInput.text.toString())}
   override fun afterTextChanged(s:android.text.Editable?){}
  })
  root.addView(button("Log out"){auth="";showLogin()},top(22));loadSnippets()
 }
 private fun saveSnippet(){
  val title=titleInput.text.toString().trim();val code=codeInput.text.toString()
  if(title.isBlank()||code.isBlank()){toast("A name and code are required");return}
  val tags=JSONArray();tagsInput.text.toString().split(",").map{it.trim()}.filter{it.isNotEmpty()}.forEach{tags.put(it)}
  val body=JSONObject().put("title",title).put("language",languageInput.text.toString().trim().ifBlank{"Other"}).put("tags",tags).put("code",code)
  val id=editingId
  request(if(id==null)"POST" else "PUT",if(id==null)"/api/snippets" else "/api/snippets/$id",body){_,err->
   if(err==null){toast(if(id==null)"Snippet saved" else "Snippet updated");clearEditor();loadSnippets()}else toast("Save failed: $err")
  }
 }
 private fun loadSnippets(query:String=""){
  request("GET","/api/snippets?q="+java.net.URLEncoder.encode(query,"UTF-8")){data,err->
   list.removeAllViews()
   if(err!=null){list.addView(label("Unable to load snippets: $err",13f,muted));return@request}
   val snippets=data?.optJSONArray("snippets")?:JSONArray()
   if(snippets.length()==0){list.addView(label("No snippets saved yet. Paste code above and save it.",14f,muted));return@request}
   for(i in 0 until snippets.length())list.addView(snippetCard(snippets.getJSONObject(i)),top(10))
   status.text="${snippets.length()} snippets · Database synced"
  }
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
  actions.addView(button("Copy"){copy(item.optString("code"))},LinearLayout.LayoutParams(0,dp(46),1f))
  actions.addView(button("Edit"){
   editingId=item.optString("id");titleInput.setText(item.optString("title"));languageInput.setText(item.optString("language"));tagsInput.setText(tagText);codeInput.setText(item.optString("code"));toast("Snippet loaded into editor")
  },LinearLayout.LayoutParams(0,dp(46),1f))
  actions.addView(button("Delete"){deleteSnippet(item.optString("id"))},LinearLayout.LayoutParams(0,dp(46),1f))
  card.addView(actions,top(10));return card
 }
 private fun deleteSnippet(id:String){
  request("DELETE","/api/snippets/$id"){_,err->if(err==null){toast("Snippet deleted");loadSnippets(searchInput.text.toString())}else toast("Delete failed: $err")}
 }
 private fun clearEditor(){editingId=null;titleInput.setText("");languageInput.setText("");tagsInput.setText("");codeInput.setText("")}
 private fun request(method:String,path:String,body:JSONObject?=null,done:(JSONObject?,String?)->Unit){
  executor.execute{
   var conn:HttpURLConnection?=null
   try{
    conn=(URL(BuildConfig.API_BASE_URL.trimEnd('/')+path).openConnection() as HttpURLConnection).apply{
     requestMethod=method;connectTimeout=15000;readTimeout=25000;setRequestProperty("Authorization",auth);setRequestProperty("Accept","application/json")
     if(body!=null){doOutput=true;setRequestProperty("Content-Type","application/json; charset=utf-8");outputStream.use{it.write(body.toString().toByteArray(Charsets.UTF_8))}}
    }
    val code=conn.responseCode;val stream=if(code in 200..299)conn.inputStream else conn.errorStream
    val text=stream?.bufferedReader()?.use{it.readText()}?:"{}";val json=JSONObject(text)
    if(code !in 200..299)throw Exception(json.optString("detail","HTTP $code"))
    runOnUiThread{done(json,null)}
   }catch(e:Exception){runOnUiThread{done(null,e.message?:"Network error")}}finally{conn?.disconnect()}
  }
 }
 private fun copy(value:String){
  val clipboard=getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
  clipboard.setPrimaryClip(android.content.ClipData.newPlainText("CodeVault snippet",value));toast("Code copied")
 }
 private fun logoView()=ImageView(this).apply{setImageResource(R.drawable.ic_codevault);scaleType=ImageView.ScaleType.FIT_CENTER}\n private fun input(h:String)=EditText(this).apply{hint=h;textSize=14f;setTextColor(white);setHintTextColor(muted);setPadding(dp(13),dp(8),dp(13),dp(8));setBackgroundColor(panel)}
 private fun label(value:String,size:Float,color:Int,bold:Boolean=false)=TextView(this).apply{text=value;textSize=size;setTextColor(color);if(bold)setTypeface(typeface,Typeface.BOLD)}
 private fun button(value:String,action:()->Unit)=Button(this).apply{text=value;textSize=13f;setTextColor(white);backgroundTintList=android.content.res.ColorStateList.valueOf(Color.rgb(28,75,139));setOnClickListener{action()}}
 private fun match()=LinearLayout.LayoutParams(-1,-2)
 private fun top(v:Int)=LinearLayout.LayoutParams(-1,-2).apply{topMargin=dp(v)}
 private fun dp(v:Int)=(v*resources.displayMetrics.density).toInt()
 private fun toast(value:String)=Toast.makeText(this,value,Toast.LENGTH_SHORT).show()
 override fun onDestroy(){executor.shutdown();super.onDestroy()}
}
