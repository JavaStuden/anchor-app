import Foundation
import AVFoundation
import MediaPlayer

// Playback and pulse scheduling live on the native main queue, independently of the web view.
@objc public final class AnchorBridge: NSObject {
    private static var speaker: AnchorSpeaker?
    private static let lock = NSLock()
    private static var last = "{}"
    fileprivate static func publish(_ value: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: value), let text = String(data: data, encoding: .utf8) else { return }
        lock.lock(); last = text; lock.unlock()
    }
    @objc public static func open(_ options: String) {
        publish([:])
        DispatchQueue.main.async {
            speaker?.shutdown("")
            guard let data = options.data(using: .utf8), let cfg = try? JSONSerialization.jsonObject(with: data) as? [String: String] else { publish(["closed": true, "error": "设备参数无效"]); return }
            publish([:]); speaker = AnchorSpeaker(cfg); speaker?.start()
        }
    }
    @objc public static func send(_ action: String, _ script: String) { DispatchQueue.main.async { speaker?.command(action,script) } }
    @objc public static func snapshot() -> String { lock.lock(); defer {lock.unlock()}; return last }
    @objc public static func close() { DispatchQueue.main.async { speaker?.shutdown(""); speaker = nil } }
}

private final class AnchorSpeaker: NSObject, AVAudioPlayerDelegate, URLSessionTaskDelegate {
    typealias Object = [String: Any]
    private var cfg: [String:String]
    private var timer: Timer?
    private lazy var network: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.httpShouldSetCookies = false; config.urlCache = nil; config.timeoutIntervalForRequest = 5; config.timeoutIntervalForResource = 12
        return URLSession(configuration: config, delegate: self, delegateQueue: .main)
    }()
    private var main: AVAudioPlayer?, insert: AVAudioPlayer?, warm: AVAudioPlayer?
    private var plan: Object?, reply: Object?, pending: Object?
    private var pool: [Object] = []
    private var generation=0, part=1, idx=0, sub=1, serial=0
    private var played=0.0, previous=0.0, lastOK=ProcessInfo.processInfo.systemUptime
    private var closed=false, paused=false, busy=false, interrupted=false, activated=false
    private var action="", script="", failed="", finished="", warmPath=""
    private var controls: [(MPRemoteCommand,Any)] = []
    private let audio = AVAudioSession.sharedInstance()
    init(_ options:[String:String]) { cfg=options; super.init() }
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
    func start() {
        let center=NotificationCenter.default
        center.addObserver(self,selector:#selector(interruption(_:)),name:AVAudioSession.interruptionNotification,object:audio)
        center.addObserver(self,selector:#selector(route(_:)),name:AVAudioSession.routeChangeNotification,object:audio)
        let keys=MPRemoteCommandCenter.shared()
        for (key, op) in [(keys.playCommand,"resume"),(keys.pauseCommand,"pause"),(keys.stopCommand,"stop")] {
            let token=key.addTarget { [weak self] _ in DispatchQueue.main.async { self?.command(op,"") }; return .success }
            controls.append((key,token))
        }
        timer=Timer.scheduledTimer(withTimeInterval:0.75,repeats:true) { [weak self] _ in self?.tick() };tick()
    }
    @objc private func route(_ n:Notification) {
        if n.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt == AVAudioSession.RouteChangeReason.oldDeviceUnavailable.rawValue { command("stop","") }
    }
    @objc private func interruption(_ n:Notification) {
        if n.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt == AVAudioSession.InterruptionType.began.rawValue {
            interrupted=true;activated=false;main?.pause();insert?.pause()
        } else {
            let flags=AVAudioSession.InterruptionOptions(rawValue:n.userInfo?[AVAudioSessionInterruptionOptionKey] as? UInt ?? 0)
            guard flags.contains(.shouldResume), ProcessInfo.processInfo.systemUptime-lastOK < 19 else { command("stop",""); return }
            interrupted=false;playIfReady()
        }
    }
    func command(_ op:String,_ id:String) {
        guard !closed,action != "release",action != "stop" || op == "release" else {return}
        action=op;script=id
        if op=="stop" || op=="release" { clearAudio() }
        if op=="pause" { paused=true;main?.pause() }
    }
    private func sample() {
        guard let p=insert else {return}
        played += min(4,max(0,p.currentTime-previous))/Double(max(0.5,p.rate)); previous=p.currentTime
    }
    private func clearAudio() {
        sample();generation+=1;main?.stop();insert?.stop();main=nil;insert=nil;warm=nil;plan=nil;reply=nil;pool=[];interrupted=false
        MPNowPlayingInfoCenter.default().nowPlayingInfo=nil
        if activated { try? audio.setActive(false,options:.notifyOthersOnDeactivation);activated=false }
    }
    func shutdown(_ message:String) {
        guard !closed else {return};closed=true;timer?.invalidate();timer=nil;network.invalidateAndCancel();clearAudio();cfg=[:]
        NotificationCenter.default.removeObserver(self)
        for (key,token) in controls {key.removeTarget(token)};controls=[]
        AnchorBridge.publish(["closed":true,"error":message])
    }
    private func request(_ path:String) -> URLRequest? {
        guard let base=cfg["base"],let token=cfg["token"],let url=URL(string:base+path) else {return nil}
        var req=URLRequest(url:url);req.setValue("anchor_account="+token,forHTTPHeaderField:"Cookie");return req
    }
    private func fetch(_ path:String,_ complete:@escaping(AVAudioPlayer?)->Void) {
        guard let req=request(path) else {complete(nil);return}
        network.dataTask(with:req) { [weak self] data,response,_ in
            guard let self=self,!self.closed else {return}
            guard (response as? HTTPURLResponse)?.statusCode==200,let data=data,data.count<=32*1024*1024,let p=try? AVAudioPlayer(data:data) else {complete(nil);return}
            p.delegate=self;p.enableRate=true;p.prepareToPlay();complete(p)
        }.resume()
    }
    private func load() {
        generation+=1;let version=generation
        main?.stop();main=nil
        guard pool.indices.contains(idx),let id=pool[idx]["id"] as? String else {shutdown("话术清单无效");return}
        let prefix="/api/live-preloads/\(id)/segments/",path=prefix+String(part)
        if warmPath==path,let p=warm {main=p;playIfReady()} else {
            fetch(path) { [weak self] player in
                guard let self=self,self.generation==version else {return}
                guard let player=player else {self.shutdown("主话术加载失败");return};self.main=player;self.playIfReady()
            }
        }
        warm=nil;warmPath=""
        if part < (pool[idx]["count"] as? Int ?? 1) {
            warmPath=prefix+String(part+1)
            fetch(warmPath) { [weak self] p in if self?.generation==version {self?.warm=p} }
        }
    }
    private func loadInsert() {
        guard let x=reply,let id=x["id"] as? String,let voice=x["voice"] as? String else {return}
        let n=sub
        fetch("/api/jobs/\(id)/segments/\(voice)/\(n)") { [weak self] player in
            guard let self=self,self.reply?["id"] as? String==id,self.sub==n else {return}
            guard let player=player else {self.failed=id;self.reply=nil;self.playIfReady();return}
            self.previous=0;self.insert=player;self.playIfReady()
        }
    }
    func audioPlayerDidFinishPlaying(_ player:AVAudioPlayer,successfully ok:Bool) {
        if player===insert,let x=reply,let id=x["id"] as? String {
            if ok {played += max(0,player.duration-previous)/Double(max(0.5,player.rate))} else {sample()}
            insert=nil;sub+=1
            if ok && sub <= (x["count"] as? Int ?? 1) {loadInsert();return}
            if ok {finished=id} else {failed=id};reply=nil;playIfReady()
        } else if player===main,pool.indices.contains(idx) {
            if !ok {shutdown("主话术解码失败");return};part+=1
            if part > (pool[idx]["count"] as? Int ?? 1) {part=1;idx+=1}
            if idx>=pool.count {idx=0;if plan?["loop"] as? Bool != true {command("pause","")}}
            load()
        }
    }
    private func playIfReady() {
        guard let p=plan,!interrupted,pool.indices.contains(idx),!closed else {return}
        if ProcessInfo.processInfo.systemUptime-lastOK>=19 {shutdown("连接超时，请重新启用发声端");return}
        if !activated {
            do {try audio.setCategory(.playback,mode:.default);try audio.setActive(true);activated=true}
            catch {shutdown("无法启用媒体播放");return}
        }
        let speed=(p["speed"] as? NSNumber)?.floatValue ?? 100,vol=((p["volume"] as? NSNumber)?.floatValue ?? 65)/100
        main?.volume=vol;insert?.volume=vol;main?.rate=speed/((pool[idx]["speed"] as? NSNumber)?.floatValue ?? 100);insert?.rate=speed/100
        if insert != nil || paused {main?.pause()}
        if let x=insert {if !x.isPlaying && !x.play() {shutdown("互动无法播放")}}
        else if !paused,let m=main,!m.isPlaying,!m.play() {shutdown("主话术无法播放")}
        MPNowPlayingInfoCenter.default().nowPlayingInfo=[MPMediaItemPropertyTitle:p["title"] as? String ?? "智能体助播", MPNowPlayingInfoPropertyPlaybackRate:paused ? 0 : 1]
    }
    private func apply(_ r:Object) {
        guard let p=r["plan"] as? Object,let rows=p["pool"] as? [Object],!rows.isEmpty else {clearAudio();return}
        let changed=plan?["track"] as? String != p["track"] as? String
        plan=p;pool=rows;paused=r["paused"] as? Bool ?? false
        if changed || !rows.indices.contains(idx) {idx=0;part=1;if p["track"] as? String != "monitor" {load()} else {main?.stop();main=nil}}
        let x=r["reply"] as? Object,id=x?["id"] as? String
        if reply?["id"] as? String != id {sample();insert?.stop();insert=nil;reply=nil}
        if let id=id,reply==nil,id != failed,id != finished {reply=x;sub=1;loadInsert()}
        playIfReady()
    }
    private func tick() {
        guard !closed else {return}
        if ProcessInfo.processInfo.systemUptime-lastOK>=19 {shutdown("发声端失联，已停止播放");return}
        if busy {return};sample()
        if pending==nil {
            serial+=1
            pending=["receiver":cfg["receiver"] ?? "","platform":cfg["platform"] ?? "","serial":serial,"action":action,"script":script,"track":plan?["track"] as? String ?? "","position":Int((main?.currentTime ?? 0)*1000),"played":played,"finished":finished,"failed":failed,"audible":main?.isPlaying==true || insert?.isPlaying==true,"interrupted":interrupted]
            action="";script=""
        }
        guard var req=request("/api/mobile/pulse"),let packet=pending else {shutdown("设备配置无效");return}
        req.httpMethod="POST";req.setValue("application/json",forHTTPHeaderField:"Content-Type");req.setValue(cfg["key"],forHTTPHeaderField:"X-Receiver-Key");req.httpBody=try? JSONSerialization.data(withJSONObject:packet);busy=true
        network.dataTask(with:req) { [weak self] data,response,_ in
            guard let self=self,!self.closed else {return};self.busy=false
            let code=(response as? HTTPURLResponse)?.statusCode ?? 0
            if [401,402,403,409,422].contains(code) {self.shutdown("会话或权益已失效，请重新连接");return}
            guard code==200,let data=data,let r=try? JSONSerialization.jsonObject(with:data) as? Object else {return}
            if packet["action"] as? String=="release" {self.shutdown("");return}
            self.lastOK=ProcessInfo.processInfo.systemUptime;self.pending=nil
            if self.action != "stop" && self.action != "release" {self.apply(r)}
            if !self.closed {AnchorBridge.publish(["state":r["state"] ?? [:],"error":r["error"] ?? ""])}
        }.resume()
    }
}
