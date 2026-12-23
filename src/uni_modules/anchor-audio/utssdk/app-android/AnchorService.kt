package uts.sdk.modules.anchorAudio

import android.app.*
import android.content.*
import android.os.*
import android.media.*
import android.media.session.MediaSession
import android.media.session.PlaybackState
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

// Credentials stay in memory. The non-exported service cannot be revived from a stale intent.
object AnchorBridge {
    @Volatile internal var pending: String? = null
    @Volatile internal var result = "{}"
    internal var service: AnchorService? = null
    private val ui = Handler(Looper.getMainLooper())
    @JvmStatic fun open(context: Context, options: String) {
        result = "{}"; pending = options
        val intent = Intent(context, AnchorService::class.java)
        if (Build.VERSION.SDK_INT >= 26) context.startForegroundService(intent) else context.startService(intent)
    }
    @JvmStatic fun snapshot() = result
    @JvmStatic fun send(action: String, script: String) { ui.post { service?.command(action,script) } }
    @JvmStatic fun close() { ui.post { pending = null; service?.finishSession("") } }
}

@Suppress("DEPRECATION")
class AnchorService : Service(), AudioManager.OnAudioFocusChangeListener {
    private val ui = Handler(Looper.getMainLooper())
    private val io = Executors.newSingleThreadExecutor()
    private val manager by lazy { getSystemService(AUDIO_SERVICE) as AudioManager }
    private lateinit var session: MediaSession
    private var opts = JSONObject()
    private var plan: JSONObject? = null
    private var reply: JSONObject? = null
    private var main: MediaPlayer? = null
    private var insert: MediaPlayer? = null
    private var warm: MediaPlayer? = null
    private var warmUrl = ""
    private var mainReady = false; private var insertReady = false; private var warmReady = false
    private var idx = 0; private var part = 1; private var sub = 1
    private var paused = false; private var interrupted = false; private var focus = false
    private var closed = false; private var busy = false
    private var serial = 0; private var pending: JSONObject? = null
    private var played = 0.0; private var previous = 0; private var replyRate = 1f
    private var finished = ""; private var failed = ""; private var action = ""; private var script = ""
    private var lastOk = SystemClock.elapsedRealtime()
    private val attrs = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()
    override fun onBind(intent: Intent?) = null
    override fun onCreate() {
        super.onCreate(); AnchorBridge.service = this
        session = MediaSession(this,"AnchorSpeaker")
        session.setCallback(object: MediaSession.Callback() {
            override fun onPlay() = command("resume", "")
            override fun onPause() = command("pause", "")
            override fun onStop() = command("stop", "")
        }); session.isActive = true
        val id = "speaker"
        if(Build.VERSION.SDK_INT >= 26) getSystemService(NotificationManager::class.java).createNotificationChannel(NotificationChannel(id,"直播播报",NotificationManager.IMPORTANCE_LOW))
        val builder = if(Build.VERSION.SDK_INT >= 26) Notification.Builder(this,id) else Notification.Builder(this)
        val stop = PendingIntent.getService(this,1,Intent(this,AnchorService::class.java).setAction("stop"),PendingIntent.FLAG_IMMUTABLE)
        val launch=packageManager.getLaunchIntentForPackage(packageName)
        if(launch!=null) builder.setContentIntent(PendingIntent.getActivity(this,2,launch,PendingIntent.FLAG_IMMUTABLE))
        startForeground(7031,builder.setSmallIcon(android.R.drawable.ic_media_play).setContentTitle("智能体助播 · 发声端").setContentText("双机已连接，点此返回直播间")
            .setOngoing(true).setStyle(Notification.MediaStyle().setMediaSession(session.sessionToken).setShowActionsInCompactView(0))
            .addAction(android.R.drawable.ic_media_pause,"结束并断开",stop).build())
    }
    override fun onStartCommand(intent: Intent?, flags:Int, startId:Int):Int {
        if(intent?.action=="stop"){ command("release","");return START_NOT_STICKY }
        val config=AnchorBridge.pending; AnchorBridge.pending=null
        if(config==null||serial>0){finishSession("请重新连接发声端");return START_NOT_STICKY}
        opts=JSONObject(config);ui.post(loop);return START_NOT_STICKY
    }
    fun command(a:String, id:String) {
        if(closed||action=="release"||action=="stop"&&a!="release")return
        action=a;script=id
        if(a=="stop"||a=="release")clearAudio()
        if(a=="pause"){paused=true;playIfReady()}
        if(a=="resume"||a=="start")interrupted=false
    }
    override fun onAudioFocusChange(change:Int) {
        focus = change==AudioManager.AUDIOFOCUS_GAIN;interrupted = !focus
        if(change==AudioManager.AUDIOFOCUS_LOSS)command("stop","")
        playIfReady()
    }
    private fun acquire():Boolean {
        if(focus)return true
        focus = manager.requestAudioFocus(this,AudioManager.STREAM_MUSIC,AudioManager.AUDIOFOCUS_GAIN)==AudioManager.AUDIOFOCUS_REQUEST_GRANTED
        if(!focus){interrupted=true;command("stop","")};return focus
    }
    private fun clearAudio() {
        sample();main?.release();insert?.release();warm?.release();main=null;insert=null;warm=null
        mainReady=false;insertReady=false;warmReady=false;plan=null;reply=null;warmUrl=""
        if(focus)manager.abandonAudioFocus(this);focus=false;interrupted=false
    }
    fun finishSession(error:String) {
        if(closed)return
        closed=true;ui.removeCallbacksAndMessages(null);clearAudio()
        AnchorBridge.result=JSONObject().put("closed",true).put("error",error).toString();stopForeground(true);stopSelf()
    }
    override fun onDestroy(){
        if(!closed)finishSession("发声服务已退出")
        if(AnchorBridge.service===this)AnchorBridge.service=null
        session.release();io.shutdownNow();opts=JSONObject();super.onDestroy()
    }
    private fun pool()=plan!!.getJSONArray("pool")
    private fun current()=pool().getJSONObject(idx)
    private fun path(n:Int)="/api/live-preloads/${current().getString("id")}/segments/$n"
    private fun prepare(url:String):MediaPlayer {
        val p=MediaPlayer();p.setAudioAttributes(attrs);p.setWakeMode(this,PowerManager.PARTIAL_WAKE_LOCK)
        p.setOnPreparedListener {
            when(it){main->mainReady=true;insert->insertReady=true;warm->warmReady=true;else->return@setOnPreparedListener}
            playIfReady()
        }
        p.setOnCompletionListener { when(it){main->advance();insert->endPart(true)} }
        p.setOnErrorListener { m,_,_-> when(m){main->finishSession("主话术加载失败，请检查网络");insert->endPart(false);warm->{warm?.release();warm=null;warmReady=false}};true }
        try {
            p.setDataSource(this,android.net.Uri.parse(opts.getString("base")+url),mapOf("Cookie" to "anchor_account="+opts.getString("token"),"android-allow-cross-domain-redirect" to "0"));p.prepareAsync()
        } catch(e:Exception){p.release();throw e}
        return p
    }
    private fun load() {
        main?.release();main=null;mainReady=false
        if(warm!=null&&warmUrl==path(part)){main=warm;mainReady=warmReady}else{warm?.release();main=prepare(path(part))}
        warm=null;warmReady=false
        if(part<current().getInt("count")){warmUrl=path(part+1);warm=prepare(warmUrl)}
        playIfReady()
    }
    private fun advance(){
        if(plan==null)return
        if(++part>current().getInt("count")){part=1;idx++}
        if(idx>=pool().length()){idx=0;if(!plan!!.getBoolean("loop"))command("pause","")}
        runCatching{load()}.onFailure{finishSession("无法读取下一段音频")}
    }
    private fun startPart(){val x=reply!!;previous=0;insertReady=false
        insert=prepare("/api/jobs/${x.getString("id")}/segments/${x.getString("voice")}/$sub")}
    private fun endPart(ok:Boolean){val x=reply?:return;sample();insert?.release();insert=null;insertReady=false
        if(ok&&++sub<=x.getInt("count")){runCatching{startPart()}.onFailure{endPart(false)};return}
        if(ok)finished=x.getString("id") else failed=x.getString("id");reply=null;playIfReady()
    }
    private fun sample(){if(!insertReady)return;val now=runCatching{insert?.currentPosition?:0}.getOrDefault(previous)
        played+=(now-previous).coerceIn(0,4000)/(1000.0*replyRate);previous=now}
    private fun playIfReady(){
        val p=plan?:return;val vol=p.getDouble("volume").toFloat()/100f;val rate=p.getInt("speed").toFloat()
        fun set(m:MediaPlayer?,ready:Boolean,run:Boolean,speed:Float){
            if(!ready||m==null)return
            if(!run||interrupted||!focus){if(m.isPlaying)m.pause();return}
            m.setVolume(vol,vol);if(!m.isPlaying)m.start()
            if(m.playbackParams.speed!=speed)m.playbackParams=m.playbackParams.setSpeed(speed)
        }
        runCatching {
            set(main,mainReady,!paused&&!insertReady,rate/current().getInt("speed"));replyRate=rate/100f
            set(insert,insertReady,true,replyRate)
        }.onFailure {finishSession("播放器状态异常，请重新连接")}
    }
    private fun apply(r:JSONObject){
        val p=r.optJSONObject("plan")
        if(p==null){clearAudio();return}
        val changed=plan?.optString("track")!=p.optString("track")
        if(changed||idx>=p.getJSONArray("pool").length()){main?.release();main=null;mainReady=false;idx=0;part=1}
        plan=p;paused=r.getBoolean("paused");if(!interrupted&&!acquire())return
        if(main==null&&p.optString("track")!="monitor")load()
        val x=r.optJSONObject("reply");val id=x?.optString("id")
        if(reply!=null && reply?.optString("id")!=id){sample();insert?.release();insert=null;insertReady=false;reply=null}
        if(x!=null&&reply==null&&id!=finished&&id!=failed){reply=x;sub=1;startPart()}
        playIfReady()
    }
    private val loop=object:Runnable{override fun run(){
        if(closed)return
        if(SystemClock.elapsedRealtime()-lastOk>19000){finishSession("发声端失联，已停止播放");return}
        if(!busy)runCatching{tick()}.onFailure{finishSession("播放服务异常")}
        if(!closed)ui.postDelayed(this,750)
    }}
    private fun tick(){
        sample();val pos=if(mainReady)main?.currentPosition?:0 else 0
        val sound=mainReady&&main?.isPlaying==true||insertReady&&insert?.isPlaying==true
        val mask=PlaybackState.ACTION_PLAY or PlaybackState.ACTION_PAUSE or PlaybackState.ACTION_STOP
        session.setPlaybackState(PlaybackState.Builder().setActions(mask).setState(if(sound)PlaybackState.STATE_PLAYING else PlaybackState.STATE_PAUSED,pos.toLong(),1f).build())
        if(pending==null){pending=JSONObject().put("receiver",opts.getString("receiver")).put("platform",opts.getString("platform"))
            .put("serial",++serial).put("action",action).put("script",script).put("position",pos).put("audible",sound).put("interrupted",interrupted)
            .put("track",plan?.optString("track")?:"").put("played",played).put("finished",finished).put("failed",failed)
            action="";script=""}
        val packet=pending!!;val config=opts;busy=true
        io.execute {
            var code=0;var response:JSONObject?=null
            try {
                val c=URL(config.getString("base")+"/api/mobile/pulse").openConnection() as HttpURLConnection
                try{c.instanceFollowRedirects=false;c.connectTimeout=4000;c.readTimeout=5000;c.requestMethod="POST";c.doOutput=true
                    c.setRequestProperty("Cookie","anchor_account="+config.getString("token"));c.setRequestProperty("X-Receiver-Key",config.getString("key"));c.setRequestProperty("Content-Type","application/json")
                    c.outputStream.use{it.write(packet.toString().toByteArray())};code=c.responseCode
                    if(code==200)response=JSONObject(c.inputStream.bufferedReader().use{it.readText()})
                }finally{c.disconnect()}
            }catch(_:Exception){}
            ui.post {
                busy=false;if(closed)return@post
                if(code in listOf(401,402,403,409,422)){finishSession("会话或权益已失效，请重新连接");return@post}
                val r=response?:return@post
                if(packet.optString("action")=="release"){finishSession("");return@post}
                lastOk=SystemClock.elapsedRealtime();pending=null
                if(action!="stop"&&action!="release")runCatching{apply(r)}.onFailure{finishSession("音频初始化失败")}
                if(!closed)AnchorBridge.result=JSONObject().put("state",r.optJSONObject("state")).put("error",r.optString("error")).toString()
            }
        }
    }
}

