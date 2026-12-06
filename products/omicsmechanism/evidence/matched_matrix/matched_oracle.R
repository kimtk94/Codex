# Independent base R QR projection and Pearson correlation.
x <- read.csv("matched_fixtures.csv",stringsAsFactors=FALSE)
out <- list()
for(id in unique(x$case)){
 d <- x[x$case==id,]
 m <- as.matrix(d[,c("m1","m2")])
 p <- t(apply(m,1,function(v){z<-v==0;ifelse(z,d$delta[1],v/sum(v)*(1-sum(z)*d$delta[1]))}))
 l <- log(p); y <- l-rowMeans(l)
 h <- cbind(d$h1,d$h2,rep(5,nrow(d)))
 q <- qr(cbind(1,d$c1,d$c2))
 safe <- function(a,b){
   if(sd(a)<1e-10||sd(b)<1e-10) return(NA_real_)
   cor(a,b)
 }
 for(i in 1:3) for(j in 1:2){
  a <- h[,i]; b <- y[,j]
  out[[length(out)+1]] <- data.frame(case=id,host=c("confounded","signal","constant")[i],microbe=c("taxon1","taxon2")[j],pearson=safe(a,b),partial=safe(qr.resid(q,a),qr.resid(q,b)))
 }
}
options(digits=17)
write.table(do.call(rbind,out),"matched_r.csv",sep=",",row.names=FALSE,quote=FALSE,na="",eol="\n")
cat("R_ROWS=",length(out),"\n",sep="")
