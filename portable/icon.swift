import Cocoa
let directory = URL(fileURLWithPath:CommandLine.arguments[1])
for size in [16,32,128,256,512] {
    for scale in [1,2] {
        let n = size * scale
        let bitmap = NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:n,pixelsHigh:n,bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0)!
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep:bitmap)
        NSGraphicsContext.current!.cgContext.scaleBy(x:CGFloat(n)/1024,y:CGFloat(n)/1024)
        let rect = NSBezierPath(roundedRect:NSRect(x:92,y:92,width:840,height:840),xRadius:192,yRadius:192)
        NSGradient(starting:NSColor(red:0.26,green:0.16,blue:0.56,alpha:1),ending:NSColor(red:0.54,green:0.42,blue:0.99,alpha:1))!.draw(in:rect,angle:65)
        let ring = NSBezierPath()
        ring.appendArc(withCenter:NSPoint(x:512,y:512),radius:261,startAngle:63,endAngle:359)
        ring.lineCapStyle = .round
        ring.lineWidth = 81
        NSColor.white.setStroke()
        ring.stroke()
        let tick = NSBezierPath()
        tick.move(to:NSPoint(x:385,y:521))
        tick.line(to:NSPoint(x:490,y:416))
        tick.line(to:NSPoint(x:766,y:708))
        tick.lineWidth = 78
        tick.lineJoinStyle = .round
        tick.lineCapStyle = .round
        NSColor(red:0.56,green:1,blue:0.84,alpha:1).setStroke()
        tick.stroke()
        NSGraphicsContext.current = nil
        let name = "icon_\(size)x\(size)" + (scale == 2 ? "@2x" : "") + ".png"
        try bitmap.representation(using:.png,properties:[:])!.write(to:directory.appendingPathComponent(name))
    }
}
