import AppKit
let folder = URL(fileURLWithPath:"build/Cadence.iconset")
try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true)
for size in [16,32,128,256,512] {
    for scale in 1...2 {
        let n = size * scale
        let image = NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:n,pixelsHigh:n,bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep:image)
        NSGraphicsContext.current!.cgContext.scaleBy(x:CGFloat(n)/1024,y:CGFloat(n)/1024)
        let base = NSBezierPath(roundedRect:NSRect(x:60,y:60,width:904,height:904),xRadius:208,yRadius:208)
        NSGradient(starting:NSColor(srgbRed:0.045,green:0.08,blue:0.15,alpha:1),ending:NSColor(srgbRed:0.14,green:0.26,blue:0.32,alpha:1))!.draw(in:base,angle:70)
        let gradient = NSGradient(colors:[.systemMint,.cyan,.systemIndigo])!
        for (i,h) in [145,350,580,390,500,275,130].enumerated() {
            gradient.interpolatedColor(atLocation:CGFloat(i)/7).setFill()
            NSBezierPath(roundedRect:NSRect(x:195+i*94,y:512-h/2,width:70,height:h),xRadius:35,yRadius:35).fill()
        }
        NSGraphicsContext.restoreGraphicsState()
        let name = "icon_\(size)x\(size)" + (scale == 2 ? "@2x" : "") + ".png"
        try image.representation(using:.png,properties:[:])!.write(to:folder.appendingPathComponent(name))
    }
}
