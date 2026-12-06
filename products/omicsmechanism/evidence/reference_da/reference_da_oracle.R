# Independent direct enumeration of fixed-reference log2 ratios.
x <- read.csv("reference_da_fixtures.csv",stringsAsFactors=FALSE)
out <- list()
for(id in unique(x$case)){
 d <- x[x$case==id,]
 blocks <- split(seq_len(nrow(d)),d$stratum)
 obs <- lapply(blocks,function(b)b[d$treated[b]==1])
 al <- lapply(seq_along(blocks),function(j)combn(blocks[[j]],length(obs[[j]]),simplify=FALSE))
 grid <- expand.grid(lapply(al,seq_along))
 rows <- list()
 for(f in c("target","stable")){
  z <- log2(d[[f]]/d$ref)
  stat <- function(a) mean(vapply(seq_along(blocks),function(j) {
    b<-blocks[[j]];t<-a[[j]]; mean(z[t])-mean(z[setdiff(b,t)])
  },numeric(1)))
  o<-stat(obs)
  null<-apply(grid,1,function(k)stat(lapply(seq_along(al),function(j)al[[j]][[k[j]]])))
  k<-sum(abs(null)>=abs(o)-1e-12)
  rows[[f]]<-data.frame(case=id,design=d$design[1],mode=d$mode[1],allocations=nrow(grid),feature=f,effect_log2_ratio=o,extreme=k,p_exact=k/nrow(grid))
 }
 a<-do.call(rbind,rows);a$bh<-p.adjust(a$p_exact,"BH");a$by<-p.adjust(a$p_exact,"BY");out[[id]]<-a
}
options(digits=17)
write.table(do.call(rbind,out),"reference_da_r.csv",sep=",",row.names=FALSE,quote=FALSE,eol="\n")
cat("R_ROWS=",nrow(do.call(rbind,out)),"\n",sep="")
